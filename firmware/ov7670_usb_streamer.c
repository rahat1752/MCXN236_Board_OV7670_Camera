/*
 * OV7670 SmartDMA -> USB CDC VCOM Streamer for FRDM-MCXN236
 *
 * Streams raw RGB565 QVGA (320x240) frames over the Target USB-C port (J11)
 * using a 12-byte little-endian binary header:
 *   bytes 0..3  : magic = {'C', 'A', 'M', '0'}
 *   bytes 4..5  : uint16_t width    (320)
 *   bytes 6..7  : uint16_t height   (240)
 *   bytes 8..11 : uint32_t byte_len (width * height * 2 = 153600)
 * followed immediately by byte_len bytes of RGB565 pixel data.
 */

#include <stdbool.h>
#include <stdint.h>
#include <string.h>

#include "fsl_common.h"
#include "fsl_lpi2c.h"
#if defined(LPFLEXCOMM_INIT_NOT_USED_IN_DRIVER) && LPFLEXCOMM_INIT_NOT_USED_IN_DRIVER
#include "fsl_lpflexcomm.h"
#endif
#include "fsl_smartdma.h"
#include "fsl_smartdma_prv.h"
#include "fsl_ov7670.h"

#include "usb_device_config.h"
#include "usb.h"
#include "usb_device.h"
#include "usb_device_class.h"
#include "usb_device_cdc_acm.h"

#include "ov7670_usb_config.h"
#include "ov7670_usb_streamer.h"

/*******************************************************************************
 * Definitions
 ******************************************************************************/
typedef struct __attribute__((packed))
{
    uint8_t  magic[4];
    uint16_t width;
    uint16_t height;
    uint32_t byte_len;
} camera_frame_header_t;

enum
{
    kStreamState_WaitFrame  = 0U,
    kStreamState_SendPixels = 1U,
};

/*******************************************************************************
 * Prototypes
 ******************************************************************************/
static void OV7670_SCCB_Init(void);
static status_t OV7670_SCCB_Send(uint8_t deviceAddress,
                                 uint32_t subAddress,
                                 uint8_t subAddressSize,
                                 const uint8_t *txBuff,
                                 uint8_t txBuffSize);
static status_t OV7670_SCCB_Receive(uint8_t deviceAddress,
                                    uint32_t subAddress,
                                    uint8_t subAddressSize,
                                    uint8_t *rxBuff,
                                    uint8_t rxBuffSize);
static void SDMA_CompleteCallback(void *param);

/*******************************************************************************
 * Variables
 ******************************************************************************/
static const ov7670_resource_t s_camResource = {
    .i2cSendFunc    = OV7670_SCCB_Send,
    .i2cReceiveFunc = OV7670_SCCB_Receive,
    .xclock         = kOV7670_InputClock24MHZ,
};

static camera_device_handle_t s_camHandle = {
    .resource = (void *)&s_camResource,
    .ops      = &ov7670_ops,
};

static volatile bool s_cameraCompleteFlag = false;
static uint16_t s_cameraBuffer[DEMO_BUFFER_WIDTH * DEMO_BUFFER_HEIGHT];
static volatile uint8_t s_smartdmaStack[32] = {0};
static smartdma_camera_param_t s_smartdmaParam;

static volatile bool s_usbTxBusy = false;
static uint8_t s_txState         = kStreamState_WaitFrame;
static const uint8_t *s_txPtr    = NULL;
static uint32_t s_txRemaining    = 0U;

/*******************************************************************************
 * Code
 ******************************************************************************/
static void OV7670_SCCB_Init(void)
{
    lpi2c_master_config_t masterConfig;

#if defined(LPFLEXCOMM_INIT_NOT_USED_IN_DRIVER) && LPFLEXCOMM_INIT_NOT_USED_IN_DRIVER
    LP_FLEXCOMM_Init(2U, LP_FLEXCOMM_PERIPH_LPI2C);
#endif

    LPI2C_MasterGetDefaultConfig(&masterConfig);
    masterConfig.baudRate_Hz = 100000U;
    LPI2C_MasterInit(LPI2C2, &masterConfig, 12000000U);
}

static status_t OV7670_SCCB_Send(uint8_t deviceAddress,
                                 uint32_t subAddress,
                                 uint8_t subAddressSize,
                                 const uint8_t *txBuff,
                                 uint8_t txBuffSize)
{
    lpi2c_master_transfer_t xfer;
    memset(&xfer, 0, sizeof(xfer));
    xfer.slaveAddress   = deviceAddress;
    xfer.direction      = kLPI2C_Write;
    xfer.subaddress     = subAddress;
    xfer.subaddressSize = subAddressSize;
    xfer.data           = (uint8_t *)txBuff;
    xfer.dataSize       = txBuffSize;
    xfer.flags          = kLPI2C_TransferDefaultFlag;
    return LPI2C_MasterTransferBlocking(LPI2C2, &xfer);
}

static status_t OV7670_SCCB_Receive(uint8_t deviceAddress,
                                    uint32_t subAddress,
                                    uint8_t subAddressSize,
                                    uint8_t *rxBuff,
                                    uint8_t rxBuffSize)
{
    lpi2c_master_transfer_t xfer;
    status_t status;

    /* SCCB read phase 1: write register subaddress followed by STOP */
    memset(&xfer, 0, sizeof(xfer));
    xfer.slaveAddress   = deviceAddress;
    xfer.direction      = kLPI2C_Write;
    xfer.subaddress     = subAddress;
    xfer.subaddressSize = subAddressSize;
    xfer.data           = NULL;
    xfer.dataSize       = 0U;
    xfer.flags          = kLPI2C_TransferDefaultFlag;
    status = LPI2C_MasterTransferBlocking(LPI2C2, &xfer);
    if (kStatus_Success != status)
    {
        return status;
    }

    /* SCCB read phase 2: read register value */
    memset(&xfer, 0, sizeof(xfer));
    xfer.slaveAddress   = deviceAddress;
    xfer.direction      = kLPI2C_Read;
    xfer.subaddress     = 0U;
    xfer.subaddressSize = 0U;
    xfer.data           = rxBuff;
    xfer.dataSize       = rxBuffSize;
    xfer.flags          = kLPI2C_TransferDefaultFlag;
    return LPI2C_MasterTransferBlocking(LPI2C2, &xfer);
}

static void SDMA_CompleteCallback(void *param)
{
    (void)param;
    s_cameraCompleteFlag = true;
}

void OV7670_USB_Init(void)
{
    camera_config_t camConfig;
    memset(&camConfig, 0, sizeof(camConfig));
    camConfig.pixelFormat = kVIDEO_PixelFormatRGB565;
    camConfig.resolution  = DEMO_CAMERA_RESOLUTION;
    camConfig.framePerSec = 30U;
    camConfig.interface   = kCAMERA_InterfaceGatedClock;

    OV7670_SCCB_Init();
    (void)CAMERA_DEVICE_Init(&s_camHandle, &camConfig);

    memset((void *)s_cameraBuffer, 0, sizeof(s_cameraBuffer));

    SMARTDMA_InitWithoutFirmware();
    SMARTDMA_InstallFirmware(SMARTDMA_CAMERA_MEM_ADDR,
                             s_smartdmaCameraFirmware,
                             SMARTDMA_CAMERA_FIRMWARE_SIZE);
    SMARTDMA_InstallCallback(SDMA_CompleteCallback, NULL);
    NVIC_EnableIRQ(SMARTDMA_IRQn);
    NVIC_SetPriority(SMARTDMA_IRQn, 3U);

    s_smartdmaParam.smartdma_stack = (uint32_t *)s_smartdmaStack;
    s_smartdmaParam.p_buffer       = (uint32_t *)s_cameraBuffer;
    SMARTDMA_Boot(DEMO_SMARTDMA_API, &s_smartdmaParam, 0x2U);
}

void OV7670_USB_OnSendComplete(void)
{
    s_usbTxBusy = false;
}

void OV7670_USB_OnBusReset(void)
{
    s_usbTxBusy   = false;
    s_txState     = kStreamState_WaitFrame;
    s_txPtr       = NULL;
    s_txRemaining = 0U;
}

void OV7670_USB_StreamTask(class_handle_t cdcAcmHandle,
                           uint8_t bulkInEndpoint,
                           uint8_t *usbTxBuf,
                           uint32_t usbTxBufSize)
{
    if ((NULL == usbTxBuf) || (usbTxBufSize < sizeof(camera_frame_header_t)))
    {
        return;
    }

    if (s_usbTxBusy)
    {
        return;
    }

    if (kStreamState_WaitFrame == s_txState)
    {
        if (!s_cameraCompleteFlag)
        {
            return;
        }
        s_cameraCompleteFlag = false;

        /* SmartDMA QVGA row-major layout is landscape (320 cols x 240 rows) */
        uint16_t frameW = (DEMO_BUFFER_WIDTH < DEMO_BUFFER_HEIGHT)
                              ? (uint16_t)DEMO_BUFFER_HEIGHT
                              : (uint16_t)DEMO_BUFFER_WIDTH;
        uint16_t frameH = (DEMO_BUFFER_WIDTH < DEMO_BUFFER_HEIGHT)
                              ? (uint16_t)DEMO_BUFFER_WIDTH
                              : (uint16_t)DEMO_BUFFER_HEIGHT;

        camera_frame_header_t hdr;
        hdr.magic[0] = 'C';
        hdr.magic[1] = 'A';
        hdr.magic[2] = 'M';
        hdr.magic[3] = '0';
        hdr.width    = frameW;
        hdr.height   = frameH;
        hdr.byte_len = (uint32_t)sizeof(s_cameraBuffer);

        memcpy(usbTxBuf, &hdr, sizeof(hdr));

        s_usbTxBusy = true;
        if (kStatus_USB_Success ==
            USB_DeviceCdcAcmSend(cdcAcmHandle, bulkInEndpoint, usbTxBuf, sizeof(hdr)))
        {
            s_txPtr       = (const uint8_t *)s_cameraBuffer;
            s_txRemaining = (uint32_t)sizeof(s_cameraBuffer);
            s_txState     = kStreamState_SendPixels;
        }
        else
        {
            s_usbTxBusy = false;
        }
    }
    else if (kStreamState_SendPixels == s_txState)
    {
        /* Keep chunk < maxPacketSize multiple to avoid extra ZLP transfers */
        uint32_t maxChunk = (usbTxBufSize > 1U) ? (usbTxBufSize - 1U) : usbTxBufSize;
        uint32_t chunk    = (s_txRemaining > maxChunk) ? maxChunk : s_txRemaining;

        memcpy(usbTxBuf, s_txPtr, chunk);

        s_usbTxBusy = true;
        if (kStatus_USB_Success ==
            USB_DeviceCdcAcmSend(cdcAcmHandle, bulkInEndpoint, usbTxBuf, chunk))
        {
            s_txPtr       += chunk;
            s_txRemaining -= chunk;
            if (0U == s_txRemaining)
            {
                s_txState = kStreamState_WaitFrame;
            }
        }
        else
        {
            s_usbTxBusy = false;
        }
    }
}

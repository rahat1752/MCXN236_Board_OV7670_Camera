/*
 * OV7670 SmartDMA -> USB CDC VCOM Streamer for FRDM-MCXN236
 */
#ifndef OV7670_USB_STREAMER_H_
#define OV7670_USB_STREAMER_H_

#include <stdint.h>
#include "usb_device_class.h"

#ifdef __cplusplus
extern "C" {
#endif

/*! @brief Initialize OV7670 over LPI2C2 (SCCB) and boot SmartDMA capture. */
void OV7670_USB_Init(void);

/*! @brief Non-blocking USB CDC frame streaming state machine; call from APPTask(). */
void OV7670_USB_StreamTask(class_handle_t cdcAcmHandle,
                           uint8_t bulkInEndpoint,
                           uint8_t *usbTxBuf,
                           uint32_t usbTxBufSize);

/*! @brief Notify streamer that the previous USB IN transfer (and any ZLP) finished. */
void OV7670_USB_OnSendComplete(void);

/*! @brief Reset USB TX state on bus reset, detach, or host port close. */
void OV7670_USB_OnBusReset(void);

#ifdef __cplusplus
}
#endif

#endif /* OV7670_USB_STREAMER_H_ */

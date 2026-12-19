/*
 * TileAgent.h
 *
 *  Created on: 3 Jul 2026
 *      Author: jondurrant
 */

#ifndef FIRMWARE_UNICORN1_TILEAGENT_H_
#define FIRMWARE_UNICORN1_TILEAGENT_H_

#include "pico/stdlib.h"
#include "Agent.h"
#include "tiny-json.h"
#include "FreeRTOS.h"
#include "message_buffer.h"
#include "MQTTInterface.h"

#define REQ_BUFFER 512
#define REQ_COUNT 5
#define REQ_JSON_POOL 16
#define IMG_BUFFER 2500

// Time between sensor reports, counted from the last message received
#define SENSOR_TIME_MS 10000

// How long an image tile shows, unless the message has a "duration" in seconds
#define TILE_TIME_S 10
#define TILE_TIME_MAX_S 3600

class TileAgent : public Agent {
public:
	static TileAgent * singleton();
	virtual ~TileAgent();


	/***
	 * Task main run loop
	 */
	virtual void run();

	/***
	 * Get the static depth required in words
	 * @return - words
	 */
	virtual configSTACK_DEPTH_TYPE getMaxStackSize();

	void processRequest(const void *req, size_t length);

	void setInterface(MQTTInterface *p);

private:
	TileAgent();
	static TileAgent * SELF;

	void processJSON();
	void processConfig();
	void sendSensors();

	void changeTimezone(int minOffset);

	// Temporaty storage buffer so we can null terminate the string
	char pBuffer[REQ_BUFFER + 1];

	// Json decoding buffer
	json_t pJsonPool[ REQ_JSON_POOL ];

	MessageBufferHandle_t xReqBuffer;

	char * pImgBuffer = NULL;

	MQTTInterface *pInterface = NULL;

	char *pPubTopic = NULL;

	// The image tile on show: when it started and how long it stays
	bool xTileShown = false;
	uint32_t xTileStart = 0;
	uint32_t xTileTimeMS = TILE_TIME_S * 1000;

};

#endif /* FIRMWARE_UNICORN1_TILEAGENT_H_ */

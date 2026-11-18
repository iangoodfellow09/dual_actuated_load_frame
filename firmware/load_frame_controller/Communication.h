#pragma once
namespace loadframe {
/** Initialize binary serial transport; no unframed debug output is emitted. */
void initializeCommunication();
/** Service bounded receive, prioritized packet queues, and nonblocking transmit. */
void processSerialCommunication();
}

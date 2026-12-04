#!/usr/bin/env bash
set -euo pipefail
task_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
task_build="$(mktemp -d)"
trap 'rm -rf "$task_build"' EXIT
g++ -std=c++17 -O1 -g -Wall -Wextra -Werror -fsanitize=address,undefined \
  -fno-omit-frame-pointer -I "$task_root/firmware/load_frame_controller" \
  "$task_root/tests/firmware/test_core.cpp" \
  "$task_root/firmware/load_frame_controller/ControllerCore.cpp" \
  "$task_root/firmware/load_frame_controller/Protocol.cpp" -o "$task_build/test_core"
"$task_build/test_core"
g++ -std=c++17 -O1 -g -Wall -Wextra -Werror -fsanitize=address,undefined \
  -fno-omit-frame-pointer -I "$task_root/tests/firmware/mocks" \
  -I "$task_root/firmware/load_frame_controller" \
  "$task_root/tests/firmware/test_communication.cpp" \
  "$task_root/firmware/load_frame_controller/ControllerCore.cpp" \
  "$task_root/firmware/load_frame_controller/Protocol.cpp" \
  "$task_root/firmware/load_frame_controller/Communication.cpp" -o "$task_build/test_communication"
"$task_build/test_communication"
g++ -std=c++17 -O1 -g -Wall -Wextra -Werror -fsanitize=address,undefined \
  -fno-omit-frame-pointer -I "$task_root/tests/firmware/mocks" \
  -I "$task_root/firmware/load_frame_controller" \
  "$task_root/tests/firmware/test_safety.cpp" \
  "$task_root/firmware/load_frame_controller/Safety.cpp" -o "$task_build/test_safety"
"$task_build/test_safety"
g++ -std=c++17 -O1 -g -Wall -Wextra -Werror -fsanitize=address,undefined \
  -fno-omit-frame-pointer -D__AVR_ATmega2560__ -DF_CPU=16000000UL \
  -I "$task_root/tests/firmware/mocks" -I "$task_root/firmware/load_frame_controller" \
  "$task_root/tests/firmware/test_motor_adapter.cpp" \
  "$task_root/firmware/load_frame_controller/MotorController.cpp" \
  "$task_root/firmware/load_frame_controller/Safety.cpp" \
  "$task_root/firmware/load_frame_controller/ControllerCore.cpp" \
  "$task_root/firmware/load_frame_controller/Protocol.cpp" -o "$task_build/test_motor_adapter"
"$task_build/test_motor_adapter"
g++ -std=c++17 -O1 -g -Wall -Wextra -Werror -fsanitize=address,undefined \
  -fno-omit-frame-pointer -DF_CPU=16000000UL \
  -I "$task_root/tests/firmware/mocks" -I "$task_root/firmware/load_frame_controller" \
  "$task_root/tests/firmware/test_acquisition.cpp" \
  "$task_root/firmware/load_frame_controller/Acquisition.cpp" \
  "$task_root/firmware/load_frame_controller/ControllerCore.cpp" \
  "$task_root/firmware/load_frame_controller/Protocol.cpp" -o "$task_build/test_acquisition"
"$task_build/test_acquisition"

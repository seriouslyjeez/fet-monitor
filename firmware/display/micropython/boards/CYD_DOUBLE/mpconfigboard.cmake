include(boards/mpconfigboard_esp32_common.cmake)
# two app slots and rollback: the display updates itself over WiFi (partitions.csv, copied into the port by build.py)
list(APPEND SDKCONFIG_DEFAULTS ${MICROPY_BOARD_DIR}/sdkconfig.board)
set(MICROPY_FROZEN_MANIFEST ${MICROPY_BOARD_DIR}/manifest.py)

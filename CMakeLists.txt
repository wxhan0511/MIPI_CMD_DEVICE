# This file is auto-generated from the template! Do not edit!
set(CMAKE_SYSTEM_NAME Generic)
set(CMAKE_SYSTEM_VERSION 1)
cmake_minimum_required(VERSION 3.31)

# specify cross-compilers and tools
set(CMAKE_C_COMPILER arm-none-eabi-gcc)
set(CMAKE_CXX_COMPILER arm-none-eabi-g++)
set(CMAKE_ASM_COMPILER  arm-none-eabi-gcc)
set(CMAKE_AR arm-none-eabi-ar)
set(CMAKE_OBJCOPY arm-none-eabi-objcopy)
set(CMAKE_OBJDUMP arm-none-eabi-objdump)
set(SIZE arm-none-eabi-size)
set(CMAKE_TRY_COMPILE_TARGET_TYPE STATIC_LIBRARY)

# project settings
project(RA_PowerEX C CXX ASM)
set(CMAKE_CXX_STANDARD 17)
set(CMAKE_C_STANDARD 11)
find_package(Python3 REQUIRED COMPONENTS Interpreter)

#Uncomment for hardware floating point
#add_compile_definitions(ARM_MATH_CM4;ARM_MATH_MATRIX_CHECK;ARM_MATH_ROUNDING)
#add_compile_options(-mfloat-abi=hard -mfpu=fpv4-sp-d16)
#add_link_options(-mfloat-abi=hard -mfpu=fpv4-sp-d16)

#Uncomment for software floating point
#add_compile_options(-mfloat-abi=soft)
add_compile_options(-mcpu=cortex-m4 -mthumb -mthumb-interwork)
add_compile_options(-ffunction-sections -fdata-sections -fno-common -fmessage-length=0)

# uncomment to mitigate c++17 absolute addresses warnings
#set(CMAKE_CXX_FLAGS "${CMAKE_CXX_FLAGS} -Wno-register")

# Enable assembler files preprocessing
add_compile_options($<$<COMPILE_LANGUAGE:ASM>:-x$<SEMICOLON>assembler-with-cpp>)

if ("${CMAKE_BUILD_TYPE}" STREQUAL "Release")
    message(STATUS "Maximum optimization for speed")
    add_compile_options(-O0)
elseif ("${CMAKE_BUILD_TYPE}" STREQUAL "RelWithDebInfo")
    message(STATUS "Maximum optimization for speed, debug info included")
    add_compile_options(-O0 -g)
elseif ("${CMAKE_BUILD_TYPE}" STREQUAL "MinSizeRel")
    message(STATUS "Maximum optimization for size")
    add_compile_options(-O0)
else ()
    message(STATUS "Minimal optimization, debug info included")
    add_compile_options(-O0 -g)
endif ()
add_compile_options(-Wa,-alh=build.lst)
include_directories(Core/Inc)
include_directories(Drivers/STM32F4xx_HAL_Driver/Inc Drivers/STM32F4xx_HAL_Driver/Inc/Legacy Drivers/CMSIS/Device/ST/STM32F4xx/Include Drivers/CMSIS/Include)
include_directories(Middlewares/Third_Party/FreeRTOS/Source/include Middlewares/Third_Party/FreeRTOS/Source/CMSIS_RTOS_V2 Middlewares/Third_Party/FreeRTOS/Source/portable/GCC/ARM_CM4F)
include_directories(Middlewares/Third_Party/AL94_USB_Composite/COMPOSITE/Core/Inc Middlewares/Third_Party/AL94_USB_Composite/COMPOSITE/App)
include_directories(Middlewares/Third_Party/AL94_USB_Composite/COMPOSITE/Class/CDC_ACM/Inc Middlewares/Third_Party/AL94_USB_Composite/COMPOSITE/Class/COMPOSITE/Inc)
include_directories(Middlewares/Third_Party/AL94_USB_Composite/COMPOSITE/Class/HID_CUSTOM/Inc Middlewares/Third_Party/AL94_USB_Composite/COMPOSITE/Target)
include_directories(Composite)
include_directories(Bsp Task utils gtb/inc driver/inc)
include_directories(GUI/widget GUI/lvgl GUI/lvgl/porting GUI/lvgl/src)
include_directories(${CMAKE_SOURCE_DIR}/inc ${CMAKE_SOURCE_DIR}/src)
# Relocate the vector table to the application slot behind the 64 KB bootloader
add_definitions(-DDEBUG -DUSE_HAL_DRIVER -DSTM32F407xx -DUSER_VECT_TAB_ADDRESS -DVECT_TAB_OFFSET=0x10000U)

file(GLOB_RECURSE SOURCES "Core/*.*" "Composite/*.*" "Middlewares/*.*" "Drivers/*.*" "Bsp/*.*" "Task/*.*" "utils/*.*" "gtb/*.*" "driver/*.*" "GUI/*.*")


add_compile_options(-mfloat-abi=hard -mfpu=fpv4-sp-d16)
add_link_options(-mfloat-abi=hard -mfpu=fpv4-sp-d16)

set(LINKER_SCRIPT ${CMAKE_SOURCE_DIR}/STM32F407VGTX_FLASH.ld)

add_link_options(-Wl,-gc-sections,--print-memory-usage,-Map=${PROJECT_BINARY_DIR}/build.map)
add_link_options(-Wl,--wrap=__retarget_lock_acquire_recursive,--wrap=__retarget_lock_release_recursive)
add_link_options(-mcpu=cortex-m4 -mthumb -mthumb-interwork)
add_link_options(-T ${LINKER_SCRIPT})

add_executable(build.elf ${SOURCES} ${LINKER_SCRIPT})
set_property(TARGET build.elf APPEND PROPERTY LINK_DEPENDS ${LINKER_SCRIPT} ${CMAKE_SOURCE_DIR}/tools/finalize_firmware.py)
option(ADC_TEST_AVDD_ONLY "Lock ADC to AVDD current for diagnostics" OFF)
if(ADC_TEST_AVDD_ONLY)
    target_compile_definitions(build.elf PRIVATE ADC_TEST_AVDD_ONLY=1)
endif()
option(ADC_TEST_FIXED_CURRENT_PGA64 "Build fixed x64 current PGA diagnostic firmware" OFF)
if(ADC_TEST_FIXED_CURRENT_PGA64)
    set_property(SOURCE Bsp/bsp_ads1256.c APPEND PROPERTY COMPILE_DEFINITIONS ADC_TEST_FIXED_CURRENT_PGA64)
endif()

set(FW_VERSION "0.0.0.1")
set(RAW_BIN_FILE ${PROJECT_BINARY_DIR}/build.raw.bin)
set(BIN_FILE ${PROJECT_BINARY_DIR}/build.bin)
set(HEX_FILE ${PROJECT_BINARY_DIR}/build.hex)
set(FACTORY_BIN_FILE ${PROJECT_BINARY_DIR}/factory.bin)
set(FACTORY_HEX_FILE ${PROJECT_BINARY_DIR}/factory.hex)
set(RELEASE_APP_BIN ${PROJECT_BINARY_DIR}/GC5_MIPI_CMD_DEVICE_Firmware_V${FW_VERSION}.bin)
set(RELEASE_APP_HEX ${PROJECT_BINARY_DIR}/GC5_MIPI_CMD_DEVICE_Firmware_V${FW_VERSION}.hex)
set(RELEASE_FACTORY_BIN ${PROJECT_BINARY_DIR}/GC5_MIPI_CMD_DEVICE_Factory_V${FW_VERSION}.bin)
set(RELEASE_FACTORY_HEX ${PROJECT_BINARY_DIR}/GC5_MIPI_CMD_DEVICE_Factory_V${FW_VERSION}.hex)
set(BOOTLOADER_SOURCE_DIR ${CMAKE_SOURCE_DIR}/bootloader)
set(BOOTLOADER_BUILD_DIR ${BOOTLOADER_SOURCE_DIR}/build)
set(BOOTLOADER_BIN ${BOOTLOADER_BUILD_DIR}/boot.bin)

add_custom_command(TARGET build.elf POST_BUILD
        COMMAND ${CMAKE_OBJCOPY} -Obinary $<TARGET_FILE:build.elf> ${RAW_BIN_FILE}
        COMMAND ${Python3_EXECUTABLE} ${CMAKE_SOURCE_DIR}/tools/finalize_firmware.py
                --app-raw ${RAW_BIN_FILE}
                --boot-bin ${BOOTLOADER_BIN}
                --app-out ${BIN_FILE}
                --factory-out ${FACTORY_BIN_FILE}
        COMMAND ${CMAKE_OBJCOPY} -I binary -O ihex --change-addresses 0x08010000 ${BIN_FILE} ${HEX_FILE}
        COMMAND ${CMAKE_OBJCOPY} -I binary -O ihex --change-addresses 0x08000000 ${FACTORY_BIN_FILE} ${FACTORY_HEX_FILE}
        COMMAND ${CMAKE_COMMAND} -E copy_if_different ${BIN_FILE} ${RELEASE_APP_BIN}
        COMMAND ${CMAKE_COMMAND} -E copy_if_different ${PROJECT_BINARY_DIR}/build.identity.json ${PROJECT_BINARY_DIR}/GC5_MIPI_CMD_DEVICE_Firmware_V${FW_VERSION}.identity.json
        COMMAND ${CMAKE_COMMAND} -E copy_if_different ${HEX_FILE} ${RELEASE_APP_HEX}
        COMMAND ${CMAKE_COMMAND} -E copy_if_different ${FACTORY_BIN_FILE} ${RELEASE_FACTORY_BIN}
        COMMAND ${CMAKE_COMMAND} -E copy_if_different ${FACTORY_HEX_FILE} ${RELEASE_FACTORY_HEX}
        COMMENT "Finalizing application CRC and building application/factory images")

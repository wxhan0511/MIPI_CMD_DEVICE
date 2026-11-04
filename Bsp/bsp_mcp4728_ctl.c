/**
 * @file       bsp_mcp4728_ctl.c
 * @brief
 * @author     wxhan
 * @version    1.0.0
 * @date       2026-01-28
 * @copyright  Copyright (c) 2026 gcoreinc
 * @license    MIT License
 */

/* Includes ------------------------------------------------------------------*/
#include "bsp_mcp4728_ctl.h"
#include "bsp_channel_sel.h"
#include "bsp_calibration.h"
#include "bsp_power.h"
#include "bsp_i2c_gpio.h"

#include <stdio.h>
#include <string.h>

#include "calibration_utils.h"

#include "pin_defs.h"
#include "utils.h"
#include "bsp_channel_sel.h"
/* Private typedef -----------------------------------------------------------*/

/* Private define ------------------------------------------------------------*/

/* Private macro -------------------------------------------------------------*/

/* Private variables ---------------------------------------------------------*/

dev_mcp4728_t dac_1 = {0xC0, DAC_LDAC1_GPIO_Port, DAC_LDAC1_Pin}; // Default address 0xC0
dev_mcp4728_t dac_2 = {0xC0, DAC_LDAC2_GPIO_Port, DAC_LDAC2_Pin};
dev_mcp4728_t dac_3 = {0xC0, DAC_LDAC3_GPIO_Port, DAC_LDAC3_Pin};
dev_mcp4728_t dac_4 = {0xC0, DAC_LDAC4_GPIO_Port, DAC_LDAC4_Pin};
dev_mcp4728_t dac_5 = {0xC0, DAC_LDAC5_GPIO_Port, DAC_LDAC5_Pin};
// I2C bus 1 device struct: configures the I2C handle and the MCP4728 device addresses
i2c_dev_t i2c_bus_1 = {
    .handle = &hi2c1,
    .dev_addr = {DAC1_ADDR, DAC2_ADDR, DAC3_ADDR, DAC4_ADDR, DAC5_ADDR},
};
i2c_dev_t i2c_bus_2 = {
    .handle = &hi2c2,
    .dev_addr = {DAC1_ADDR, DAC2_ADDR, DAC3_ADDR, DAC4_ADDR, DAC5_ADDR},
};

//
dac_dev_t dac_chips[DAC_CHIP_MAX] = {
    {.i2c_bus = &i2c_bus_2, .chip_index = DAC_CHIP_1, .vref = {1, 1, 1, 1}, .gain = {MCP4728_GAIN_2, MCP4728_GAIN_2, MCP4728_GAIN_2, MCP4728_GAIN_2}, .val = {1500, 1500, 1500, 1500}},
    {.i2c_bus = &i2c_bus_2, .chip_index = DAC_CHIP_2, .vref = {1, 1, 1, 1}, .gain = {MCP4728_GAIN_2, MCP4728_GAIN_2, MCP4728_GAIN_2, MCP4728_GAIN_2}, .val = {1500, 1500, 1500, 1500}},
    {.i2c_bus = &i2c_bus_2, .chip_index = DAC_CHIP_3, .vref = {1, 1, 1, 1}, .gain = {MCP4728_GAIN_2, MCP4728_GAIN_2, MCP4728_GAIN_2, MCP4728_GAIN_2}, .val = {1500, 1500, 1500, 1500}},
    {.i2c_bus = &i2c_bus_2, .chip_index = DAC_CHIP_4, .vref = {1, 1, 1, 1}, .gain = {MCP4728_GAIN_2, MCP4728_GAIN_2, MCP4728_GAIN_2, MCP4728_GAIN_2}, .val = {1500, 1500, 1500, 1500}},
    {.i2c_bus = &i2c_bus_2, .chip_index = DAC_CHIP_5, .vref = {1, 1, 1, 1}, .gain = {MCP4728_GAIN_2, MCP4728_GAIN_2, MCP4728_GAIN_2, MCP4728_GAIN_2}, .val = {1500, 1500, 1500, 1500}}};
// 1. Mapping table, sorted by DAC chip number and then channel number in ascending order
dac_config_table_t dac_config_table[20] = {
    //  Last voltage address                              | Offset address                                        | Gain address                                         | Chip      | Name         | Chan  | Inv| id | res | Enable                    | Disable
    {&g_calibration_manager.data.vcc_last_voltage, &g_calibration_manager.data.da_data.vcc_set_offset, &g_calibration_manager.data.da_data.vcc_set_gain, DAC_CHIP_1, "VCC", 0, 0, 0, 0, bsp_power_single_enable, bsp_power_single_disable, "CtrlV+1"},
    {&g_calibration_manager.data.iovcc_last_voltage, &g_calibration_manager.data.da_data.iovcc_set_offset, &g_calibration_manager.data.da_data.iovcc_set_gain, DAC_CHIP_1, "IOVCC", 1, 0, 1, 0, bsp_power_single_enable, bsp_power_single_disable, "CtrlV+2"},
    {&g_calibration_manager.data.vsp_last_voltage, &g_calibration_manager.data.da_data.vsp_set_offset, &g_calibration_manager.data.da_data.vsp_set_gain, DAC_CHIP_1, "VSP", 2, 0, 2, 0, bsp_power_single_enable, bsp_power_single_disable, "CtrlV+3"},
    {&g_calibration_manager.data.vsn_last_voltage, &g_calibration_manager.data.da_data.vsn_set_offset, &g_calibration_manager.data.da_data.vsn_set_gain, DAC_CHIP_1, "VSN", 3, 1, 3, 0, bsp_power_single_enable, bsp_power_single_disable, "CtrlV-1"},
    {&g_calibration_manager.data.vcc_ref_last, &g_calibration_manager.data.da_data.vcc_ref_offset, &g_calibration_manager.data.da_data.vcc_ref_gain, DAC_CHIP_2, "VCC_LimRef", 0, 0, 4, 0, bsp_power_single_enable, bsp_power_single_disable, "LIMREF1"},
    {&g_calibration_manager.data.iovcc_ref_last, &g_calibration_manager.data.da_data.iovcc_ref_offset, &g_calibration_manager.data.da_data.iovcc_ref_gain, DAC_CHIP_2, "IOVCC_LimRef", 1, 0, 5, 0, bsp_power_single_enable, bsp_power_single_disable, "LIMREF2"},
    {&g_calibration_manager.data.vsp_ref_last, &g_calibration_manager.data.da_data.vsp_ref_offset, &g_calibration_manager.data.da_data.vsp_ref_gain, DAC_CHIP_2, "VSP_LimRef", 2, 0, 6, 0, bsp_power_single_enable, bsp_power_single_disable, "LIMREF3"},
    {&g_calibration_manager.data.vsn_ref_last, &g_calibration_manager.data.da_data.vsn_ref_offset, &g_calibration_manager.data.da_data.vsn_ref_gain, DAC_CHIP_2, "VSN_LimRef", 3, 1, 7, 0, bsp_power_single_enable, bsp_power_single_disable, "LIMREF-1"},
    {&g_calibration_manager.data.avdd_last_voltage, &g_calibration_manager.data.da_data.avdd_set_offset, &g_calibration_manager.data.da_data.avdd_set_gain, DAC_CHIP_3, "AVDD", 0, 0, 8, 0, bsp_power_single_enable, bsp_power_single_disable, "CtrlV+4"},
    {&g_calibration_manager.data.vdd_last_voltage, &g_calibration_manager.data.da_data.vdd_set_offset, &g_calibration_manager.data.da_data.vdd_set_gain, DAC_CHIP_3, "VDD", 1, 0, 9, 0, bsp_power_single_enable, bsp_power_single_disable, "CtrlV+5"},
    {&g_calibration_manager.data.elvdd_last_voltage, &g_calibration_manager.data.da_data.elvdd_set_offset, &g_calibration_manager.data.da_data.elvdd_set_gain, DAC_CHIP_3, "ELVDD", 2, 0, 10, 0, bsp_power_single_enable, bsp_power_single_disable, "CtrlV+6"},
    {&g_calibration_manager.data.elvss_last_voltage, &g_calibration_manager.data.da_data.elvss_set_offset, &g_calibration_manager.data.da_data.elvss_set_gain, DAC_CHIP_3, "ELVSS", 3, 1, 11, 0, bsp_power_single_enable, bsp_power_single_disable, "CtrlV-2"},
    {&g_calibration_manager.data.avdd_ref_last, &g_calibration_manager.data.da_data.avdd_ref_offset, &g_calibration_manager.data.da_data.avdd_ref_gain, DAC_CHIP_4, "AVDD_LimRef", 0, 0, 12, 0, bsp_power_single_enable, bsp_power_single_disable, "LIMREF4"},
    {&g_calibration_manager.data.vdd_ref_last, &g_calibration_manager.data.da_data.vdd_ref_offset, &g_calibration_manager.data.da_data.vdd_ref_gain, DAC_CHIP_4, "VDD_LimRef", 1, 0, 13, 0, bsp_power_single_enable, bsp_power_single_disable, "LIMREF5"},
    {&g_calibration_manager.data.elvdd_ref_last, &g_calibration_manager.data.da_data.elvdd_ref_offset, &g_calibration_manager.data.da_data.elvdd_ref_gain, DAC_CHIP_4, "ELVDD_LimRef", 2, 0, 14, 0, bsp_power_single_enable, bsp_power_single_disable, "LIMREF6"},
    {&g_calibration_manager.data.elvss_ref_last, &g_calibration_manager.data.da_data.elvss_ref_offset, &g_calibration_manager.data.da_data.elvss_ref_gain, DAC_CHIP_4, "ELVSS_LimRef", 3, 1, 15, 0, bsp_power_single_enable, bsp_power_single_disable, "LIMREF-2"},
    {&g_calibration_manager.data.v_level_shift_last, &g_calibration_manager.data.da_data.v_level_shift_offset, &g_calibration_manager.data.da_data.v_level_shift_gain, DAC_CHIP_5, "V_LEVEL_SHIFT", 3, 0, 16, 0, bsp_power_single_enable, bsp_power_single_disable, "VLSHIFT"},
    {&g_calibration_manager.data.ref_freq_last, &g_calibration_manager.data.da_data.ref_freq_offset, &g_calibration_manager.data.da_data.ref_freq_gain, DAC_CHIP_5, "REF_FREQ", 2, 0, 17, 0, bsp_power_single_enable, bsp_power_single_disable, "Ctrl_REFFREQ"},
    {&g_calibration_manager.data.vadj_p_last, &g_calibration_manager.data.da_data.vadj_p_offset, &g_calibration_manager.data.da_data.vadj_p_gain, DAC_CHIP_5, "VADJ_P", 1, 0, 18, 0, bsp_power_single_enable, bsp_power_single_disable, "Ctrl_VADJP"},
    {&g_calibration_manager.data.vadj_n_last, &g_calibration_manager.data.da_data.vadj_n_offset, &g_calibration_manager.data.da_data.vadj_n_gain, DAC_CHIP_5, "VADJ_N", 0, 1, 19, 0, bsp_power_single_enable, bsp_power_single_disable, "Ctrl_VADJN"},
};
/* Private function prototypes -----------------------------------------------*/

/* Private functions ---------------------------------------------------------*/

void bsp_power_all_disable()
{
    VSN_DISABLE_POWEREN_N_1();
    ELVSS_DISABLE_POWEREN_N_2();
    VCC_DISABLE_POWEREN_P_1();
    IOVCC_DISABLE_POWEREN_P_2();
    VSP_DISABLE_POWEREN_P_3();
    AVDD_DISABLE_POWEREN_P_4();
    VDD_DISABLE_POWEREN_P_5();
    ELVDD_DISABLE_POWEREN_P_6();
    // ADJ+ ADJ- no need to enable
}
void bsp_power_all_enable()
{
    VSN_ENABLE_POWEREN_N_1();
    ELVSS_ENABLE_POWEREN_N_2();
    VCC_ENABLE_POWEREN_P_1();
    IOVCC_ENABLE_POWEREN_P_2();
    VSP_ENABLE_POWEREN_P_3();
    AVDD_ENABLE_POWEREN_P_4();
    VDD_ENABLE_POWEREN_P_5();
    ELVDD_ENABLE_POWEREN_P_6();
    // ADJ+ ADJ- no need to disable
}

static void bsp_cali_and_write_power(uint8_t power_id)
{

    dac_config_table_t *cfg = &dac_config_table[power_id];
    float val = *(cfg->last_voltage);

    val = (val - *(cfg->offset)) / (*(cfg->gain));
    MIPI_CMD_DEBUG("%s,%s: vi = %.2f mV (vo=%.2f mV, offset=%.2f, gain=%.2f)\r\n",
                   cfg->name, cfg->name1, val, *(cfg->last_voltage), *(cfg->offset), *(cfg->gain));
    MIPI_CMD_DEBUG("channel = %d, last_voltage = %.2f mV\r\n", cfg->channel, *(cfg->last_voltage));
    // Maximum output voltage 4.096V
    dac_chips[cfg->chip].val[cfg->channel] = float_to_uint16_round(val);

    if (bsp_dac_single_voltage_set(&dac_chips[cfg->chip], cfg->channel, dac_chips[cfg->chip].val[cfg->channel], 0) != BSP_OK)
    {
        MIPI_CMD_DEBUG("%s set voltage failed\r\n", cfg->name);
    }
    single_mcp4728_sync_update(power_id);
}

static void bsp_set_power_headroom(void)
{
    static const uint8_t output_ids[] = {0, 1, 2, 3, 8, 9, 10, 11};
    float max_positive = 0.0f;
    float min_negative = 0.0f;

    for (uint8_t i = 0; i < sizeof(output_ids) / sizeof(output_ids[0]); i++)
    {
        dac_config_table_t *cfg = &dac_config_table[output_ids[i]];
        float voltage = *(cfg->last_voltage);
        if (cfg->inverse)
        {
            if (voltage < min_negative)
                min_negative = voltage;
        }
        else if (voltage > max_positive)
        {
            max_positive = voltage;
        }
    }

    // Voltages are in mV; keep 1.5 V of headroom on both supply rails.
    g_calibration_manager.data.vadj_p_last = max_positive + 1500.0f;
    g_calibration_manager.data.vadj_n_last = min_negative - 1500.0f;
    bsp_cali_and_write_power(18);
    bsp_cali_and_write_power(19);
}

void bsp_cali_and_set_power(uint8_t power_id)
{
    if (power_id >= sizeof(dac_config_table) / sizeof(dac_config_table[0]))
        return;

    if (power_id < 4 || (power_id >= 8 && power_id < 12))
        bsp_set_power_headroom();

    bsp_cali_and_write_power(power_id);
}
void all_mcp4728_sync_update()
{
    DAC_LDAC_1_L();
    DAC_LDAC_2_L();
    DAC_LDAC_3_L();
    DAC_LDAC_4_L();
    DAC_LDAC_5_L();
}
void single_mcp4728_sync_update(uint8_t power_id)
{
    // Return directly on invalid values
    if (power_id > 19)
        return;

    // Range-based checks to avoid redundant cases
    if (power_id < 4)
        DAC_LDAC_1_L();
    else if (power_id < 8)
        DAC_LDAC_2_L();
    else if (power_id < 12)
        DAC_LDAC_3_L();
    else if (power_id < 16)
        DAC_LDAC_4_L();
    else
        DAC_LDAC_5_L(); // 16-19
}
void bsp_dac_init()
{
    mcp4728_device_init(); // Initialize 5 DAC addresses
    I2C_CTRL_init();
    HAL_I2C_DeInit(&hi2c2);
    HAL_I2C_Init(&hi2c2); // After using the bit-banged I2C, the hardware I2C must be re-initialized

    bsp_power_all_disable();
    bsp_limit_current_reset();
    // Print the restored voltage information
    MIPI_CMD_INFO("Restore the voltage set last time\r\n");
    ADS1256_DEBUG("VSN : %f mV\r\n", g_calibration_manager.data.vsn_last_voltage);
    ADS1256_DEBUG("ELVSS : %f mV\r\n", g_calibration_manager.data.elvss_last_voltage);
    ADS1256_DEBUG("VCC : %f mV\r\n", g_calibration_manager.data.vcc_last_voltage);
    ADS1256_DEBUG("IOVCC : %f mV\r\n", g_calibration_manager.data.iovcc_last_voltage);
    ADS1256_DEBUG("VSP : %f mV\r\n", g_calibration_manager.data.vsp_last_voltage);
    ADS1256_DEBUG("AVDD : %f mV\r\n", g_calibration_manager.data.avdd_last_voltage);
    ADS1256_DEBUG("VDD : %f mV\r\n", g_calibration_manager.data.vdd_last_voltage);
    ADS1256_DEBUG("ELVDD : %f mV\r\n", g_calibration_manager.data.elvdd_last_voltage);
    ADS1256_DEBUG("-----------------------------------\r\n");
    //---------------------------------------------------------------------------------------------------------
    ADS1256_DEBUG("VCC_LimCur : %f mA\r\n", g_calibration_manager.data.vcc_ref_last);
    ADS1256_DEBUG("IOVCC_LimCur : %f mA\r\n", g_calibration_manager.data.iovcc_ref_last);
    ADS1256_DEBUG("VSP_LimCur : %f mA\r\n", g_calibration_manager.data.vsp_ref_last);
    ADS1256_DEBUG("VSN_LimCur : %f mA\r\n", g_calibration_manager.data.vsn_ref_last);
    ADS1256_DEBUG("AVDD_LimCur : %f mA\r\n", g_calibration_manager.data.avdd_ref_last);
    ADS1256_DEBUG("VDD_LimCur : %f mA\r\n", g_calibration_manager.data.vdd_ref_last);
    ADS1256_DEBUG("ELVSS_LimCur : %f mA\r\n", g_calibration_manager.data.elvss_ref_last);
    ADS1256_DEBUG("ELVDD_LimCur : %f mA\r\n", g_calibration_manager.data.elvdd_ref_last);
    ADS1256_DEBUG("-----------------------------------\r\n");
    //---------------------------------------------------------------------------------------------------------
    ADS1256_DEBUG("V_LEVEL_SHIFT vi: %f mV\r\n", g_calibration_manager.data.v_level_shift_last);
    ADS1256_DEBUG("VADJ_P: %f mV\r\n", g_calibration_manager.data.vadj_p_last);
    ADS1256_DEBUG("VADJ_N: %f mV\r\n", g_calibration_manager.data.vadj_n_last);
    ADS1256_DEBUG("-----------------------------------\r\n");

    // Set the supply rails before restoring any output voltage.
    bsp_set_power_headroom();
    for (int i = 0; i < sizeof(dac_config_table) / sizeof(dac_config_table_t); i++)
    {
        if (i != 18 && i != 19)
            bsp_cali_and_write_power(i);
    }

    LEVEL_SHIFT_ENABLE();
}

void mcp4728_device_init()
{
    bsp_mcp4728_change_address(&dac_1, DAC1_ADDR);
    printf("DAC1 initialized with address 0x%x\r\n", bsp_mcp4728_read_address(&dac_1));
    bsp_mcp4728_change_address(&dac_2, DAC2_ADDR);
    printf("DAC2 initialized with address 0x%x\r\n", bsp_mcp4728_read_address(&dac_2));
    bsp_mcp4728_change_address(&dac_3, DAC3_ADDR);
    printf("DAC3 initialized with address 0x%x\r\n", bsp_mcp4728_read_address(&dac_3));
    bsp_mcp4728_change_address(&dac_4, DAC4_ADDR);
    printf("DAC4 initialized with address 0x%x\r\n", bsp_mcp4728_read_address(&dac_4));
    bsp_mcp4728_change_address(&dac_5, DAC5_ADDR);
    printf("DAC5 initialized with address 0x%x\r\n", bsp_mcp4728_read_address(&dac_5));
}

void bsp_power_single_enable(uint8_t power_id)
{
    switch (power_id)
    {
    case 0:
        VCC_ENABLE_POWEREN_P_1();
        M_SPI_DEBUG("VCC_ENABLE_POWEREN_P_1\r\n");
        break;
    case 1:
        IOVCC_ENABLE_POWEREN_P_2();
        M_SPI_DEBUG("IOVCC_ENABLE_POWEREN_P_2\r\n");
        break;
    case 2:
        VSP_ENABLE_POWEREN_P_3();
        M_SPI_DEBUG("VSP_ENABLE_POWEREN_P_3\r\n");
        break;
    case 3:
        VSN_ENABLE_POWEREN_N_1();
        // M_SPI_DEBUG("VSN_ENABLE_POWEREN_N_1\r\n");
        break;
    case 4:
    case 5:
    case 6:
    case 7:
    case 12:
    case 13:
    case 14:
    case 15:
        bsp_limit_current_reset();
        break;
    case 8:
        AVDD_ENABLE_POWEREN_P_4();
        M_SPI_DEBUG("AVDD_ENABLE_POWEREN_P_4\r\n");
        break;
    case 9:
        VDD_ENABLE_POWEREN_P_5();
        M_SPI_DEBUG("VDD_ENABLE_POWEREN_P_5\r\n");
        break;
    case 10:
        ELVDD_ENABLE_POWEREN_P_6();
        M_SPI_DEBUG("ELVDD_ENABLE_POWEREN_P_6\r\n");
        break;
    case 11:
        ELVSS_ENABLE_POWEREN_N_2();
        M_SPI_DEBUG("ELVSS_ENABLE_POWEREN_N_2\r\n");
        break;
    case 16:
        LEVEL_SHIFT_ENABLE();
        M_SPI_DEBUG("LEVEL_SHIFT_ENABLE\r\n");
        break;
    default:
        MIPI_CMD_DEBUG("other power_id: %d\r\n no need to handle", power_id);
        break;
    }
}

void bsp_power_single_disable(uint8_t power_id)
{
    switch (power_id)
    {
    case 0:
        VCC_DISABLE_POWEREN_P_1();
        // printf("VCC_DISABLE_POWEREN_P_1\r\n");
        break;
    case 1:
        IOVCC_DISABLE_POWEREN_P_2();
        // printf("IOVCC_DISABLE_POWEREN_P_2\r\n");
        break;
    case 2:
        VSP_DISABLE_POWEREN_P_3();
        // printf("VSP_DISABLE_POWEREN_P_3\r\n");
        break;
    case 3:
        VSN_DISABLE_POWEREN_N_1();
        // printf("VSN_DISABLE_POWEREN_N_1\r\n");
        break;
    case 4:
    case 5:
    case 6:
    case 7:
    case 12:
    case 13:
    case 14:
    case 15:
        bsp_limit_current_reset();
        break;
    case 8:
        AVDD_DISABLE_POWEREN_P_4();
        // printf("AVDD_DISABLE_POWEREN_P_4\r\n");
        break;
    case 9:
        VDD_DISABLE_POWEREN_P_5();
        // printf("VDD_DISABLE_POWEREN_P_5\r\n");
        break;
    case 10:
        ELVDD_DISABLE_POWEREN_P_6();
        // printf("ELVDD_DISABLE_POWEREN_P_6\r\n");
        break;
    case 11:
        ELVSS_DISABLE_POWEREN_N_2();
        // printf("ELVSS_DISABLE_POWEREN_N_2\r\n");
        break;
    case 16:
        LEVEL_SHIFT_DISABLE();
        // printf("LEVEL_SHIFT_DISABLE\r\n");
        break;
    default:
        // MIPI_CMD_DEBUG("other power_id: %d\r\n no need to handle\r\n", power_id);
        break;
    }
}
void test_mcp4728()
{
    mcp4728_device_init();

    bsp_dac_init();
}

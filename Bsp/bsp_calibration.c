/************************************************************
 * @file       bsp_calibration.c
 * @brief      calibration
 * @author     wxhan
 * @version    1.0.0
 * @date       2025-08-06
 * @copyright  Copyright (c) 2025 gcoreinc
 * @license    MIT License
 ************************************************************/

/*==================== 1. Includes ====================*/
#include "bsp_calibration.h"
#include "bsp_spi_flash.h"
#include <string.h>
#include <stdio.h>
#include "crc.h"
#include "math.h"

/*==================== 2. Macro definitions ====================*/
// Add file-specific macro definitions here

/*==================== 3. Type definitions (structs, enums, aliases) ====================*/
// No new type definitions in this file; related types are defined in the .h file

/*==================== 4. Global variables ====================*/
calibration_manager_t g_calibration_manager = {0};

/* Preserve the existing Flash layout. Two extension slots are selected by the
 * CRC-protected reserved words in the original calibration record. */
#define MA2_MAGIC 0x4D413202UL
#define MA3_MAGIC 0x4D413303UL
#define MA2_SLOT(n) (W25Q256_CALIBRATION_START + 0x2000UL + (n) * 0x1000UL)
static float ma2_values[64];
static bool ma2_loaded;
static bool ma3_active;

HAL_StatusTypeDef calibration_channel_save(uint8_t group, uint8_t rail, const float *v)
{
    if (rail >= 8 || (group != 1 && group != 3 && group != 5)) return HAL_ERROR;
    unsigned count = group == 5 ? 8 : 4;
    for (unsigned i = 0; i < count; ++i)
        if (!isfinite(v[i]) || fabsf(v[i]) > 1e12f ||
            (i < (group == 5 ? 6U : 4U) && i % 2 == 0 && fabsf(v[i]) < 1e-12f)) return HAL_ERROR;
    calibration_data_t *cal = &g_calibration_manager.data;
    if (group == 5)
    {
        /* Initialize other rails from their active fit; never invent identity coefficients. */
        float merged[64];
        float *legacy_k[] = {&cal->ad_data.ch3_gain, &cal->ad_data.ch4_gain, &cal->ad_data.ch5_gain, &cal->ad_data.ch6_gain,
            &cal->ad_data.ch1_gain[7], &cal->ad_data.ch7_gain, &cal->ad_data.ch1_gain[2], &cal->ad_data.ch1_gain[3]};
        float *legacy_b[] = {&cal->ad_data.ch3_offset, &cal->ad_data.ch4_offset, &cal->ad_data.ch5_offset, &cal->ad_data.ch6_offset,
            &cal->ad_data.ch1_offset[7], &cal->ad_data.ch7_offset, &cal->ad_data.ch1_offset[2], &cal->ad_data.ch1_offset[3]};
        for (unsigned r = 0; r < 8; ++r)
        {
            float *m = &merged[r*8];
            if (ma2_loaded && cal->reserved[0] == MA3_MAGIC)
                memcpy(m, &ma2_values[r*8], 8*sizeof(float));
            else if (ma2_loaded && cal->reserved[0] == MA2_MAGIC)
            {
                const float *old = &ma2_values[r*5];
                /* These rails were using the first pair only. Keep that
                 * behavior when another rail is updated to MA3. */
                m[0]=m[2]=m[4]=old[0]; m[1]=m[3]=m[5]=old[1]; m[6]=0; m[7]=1;
            }
            else
            {
                m[0]=m[2]=m[4]=*legacy_k[r]; m[1]=m[3]=m[5]=*legacy_b[r]; m[6]=0; m[7]=1;
            }
        }
        memcpy(&merged[rail*8], v, 8*sizeof(float));
        return calibration_ma3_save(merged);
    }
    static calibration_data_t previous;
    previous = *cal;
    if (group == 1)
    {
        float *k[] = {&cal->da_data.vcc_set_gain,&cal->da_data.iovcc_set_gain,&cal->da_data.vsp_set_gain,&cal->da_data.vsn_set_gain,
            &cal->da_data.avdd_set_gain,&cal->da_data.vdd_set_gain,&cal->da_data.elvdd_set_gain,&cal->da_data.elvss_set_gain};
        float *b[] = {&cal->da_data.vcc_set_offset,&cal->da_data.iovcc_set_offset,&cal->da_data.vsp_set_offset,&cal->da_data.vsn_set_offset,
            &cal->da_data.avdd_set_offset,&cal->da_data.vdd_set_offset,&cal->da_data.elvdd_set_offset,&cal->da_data.elvss_set_offset};
        const uint8_t mux[] = {0,1,7,3,6,4,5,2};
        *k[rail]=v[0]; *b[rail]=v[1]; cal->ad_data.ch0_gain[mux[rail]]=v[2]*1000; cal->ad_data.ch0_offset[mux[rail]]=v[3];
    }
    else
    {
        float *k0[] = {&cal->ad_data.ch3_gain_ua,&cal->ad_data.ch4_gain_ua,&cal->ad_data.ch5_gain_ua,&cal->ad_data.ch6_gain_ua,
            &cal->ad_data.ch1_gain_ua[7],&cal->ad_data.ch7_gain_ua,&cal->ad_data.ch1_gain_ua[2],&cal->ad_data.ch1_gain_ua[3]};
        float *b0[] = {&cal->ad_data.ch3_offset_ua,&cal->ad_data.ch4_offset_ua,&cal->ad_data.ch5_offset_ua,&cal->ad_data.ch6_offset_ua,
            &cal->ad_data.ch1_offset_ua[7],&cal->ad_data.ch7_offset_ua,&cal->ad_data.ch1_offset_ua[2],&cal->ad_data.ch1_offset_ua[3]};
        float *k1[] = {&cal->ad_data.ch3_gain_ua1,&cal->ad_data.ch4_gain_ua1,&cal->ad_data.ch5_gain_ua1,&cal->ad_data.ch6_gain_ua1,
            &cal->ad_data.ch1_gain_ua1[7],&cal->ad_data.ch7_gain_ua1,&cal->ad_data.ch1_gain_ua1[2],&cal->ad_data.ch1_gain_ua1[3]};
        float *b1[] = {&cal->ad_data.ch3_offset_ua1,&cal->ad_data.ch4_offset_ua1,&cal->ad_data.ch5_offset_ua1,&cal->ad_data.ch6_offset_ua1,
            &cal->ad_data.ch1_offset_ua1[7],&cal->ad_data.ch7_offset_ua1,&cal->ad_data.ch1_offset_ua1[2],&cal->ad_data.ch1_offset_ua1[3]};
        if (v[0] <= 0 || v[2] <= 0) return HAL_ERROR;
        *k0[rail]=v[0]; *b0[rail]=v[1]; *k1[rail]=v[2]; *b1[rail]=v[3];
    }
    HAL_StatusTypeDef result = calibration_save();
    if (result != HAL_OK) *cal = previous;
    return result;
}

static bool ma2_valid(const float *v)
{
    for (unsigned i = 0; i < 40; ++i)
        if (!isfinite(v[i]) || fabsf(v[i]) > 1e12f)
            return false;
    for (unsigned i = 0; i < 8; ++i)
        if (v[i*5] <= 1e-12f || v[i*5+2] <= 1e-12f)
            return false;
    return true;
}

static bool ma3_valid(const float *v)
{
    for (unsigned i = 0; i < 64; ++i)
        if (!isfinite(v[i]) || fabsf(v[i]) > 1e12f) return false;
    for (unsigned i = 0; i < 8; ++i)
        if (v[i*8] <= 1e-12f || v[i*8+2] <= 1e-12f || v[i*8+4] <= 1e-12f ||
            v[i*8+6] >= v[i*8+7]) return false;
    return true;
}

void calibration_ma2_load(void)
{
    calibration_data_t *cal = &g_calibration_manager.data;
    ma2_loaded = false;
    if ((cal->reserved[0] != MA2_MAGIC && cal->reserved[0] != MA3_MAGIC) || cal->reserved[2] > 1)
        return;
    ma3_active = cal->reserved[0] == MA3_MAGIC;
    unsigned size = (ma3_active ? 64 : 40)*sizeof(float);
    bsp_flash_read((uint8_t *)ma2_values, MA2_SLOT(cal->reserved[2]), size);
    ma2_loaded = (ma3_active ? ma3_valid(ma2_values) : ma2_valid(ma2_values)) &&
        calibration_calculate_crc32((uint8_t *)ma2_values, size) == cal->reserved[1];
    printf("[CALI] ma%u Flash load: %s\r\n", ma3_active ? 3 : 2, ma2_loaded ? "OK" : "INVALID - legacy fallback");
}

static HAL_StatusTypeDef calibration_ma_save(const float *values, bool three)
{
    if (!(three ? ma3_valid(values) : ma2_valid(values))) return HAL_ERROR;
    unsigned size = (three ? 64 : 40)*sizeof(float);
    calibration_data_t *cal = &g_calibration_manager.data;
    uint32_t old_reserved[4];
    memcpy(old_reserved, cal->reserved, sizeof(old_reserved));
    const uint32_t slot = (cal->reserved[0] == MA2_MAGIC || cal->reserved[0] == MA3_MAGIC) ? (cal->reserved[2] ^ 1U) : 0;
    if (slot > 1) return HAL_ERROR;
    float verify[64];
    if (!bsp_flash_write((uint8_t *)values, MA2_SLOT(slot), size)) return HAL_ERROR;
    bsp_flash_read((uint8_t *)verify, MA2_SLOT(slot), size);
    if (memcmp(values, verify, size) != 0) return HAL_ERROR;
    cal->reserved[0] = three ? MA3_MAGIC : MA2_MAGIC;
    cal->reserved[1] = calibration_calculate_crc32((uint8_t *)verify, size);
    cal->reserved[2] = slot;
    if (calibration_save() != HAL_OK)
    {
        memcpy(cal->reserved, old_reserved, sizeof(old_reserved));
        return HAL_ERROR;
    }
    memcpy(ma2_values, verify, size);
    ma3_active = three;
    ma2_loaded = true;
    return HAL_OK;
}

HAL_StatusTypeDef calibration_ma2_save(const float values[40]) { return calibration_ma_save(values, false); }
HAL_StatusTypeDef calibration_ma3_save(const float values[64]) { return calibration_ma_save(values, true); }

bool calibration_ma2_select(uint8_t rail, float raw, float *gain, float *offset)
{
    if (!ma2_loaded || (g_calibration_manager.data.reserved[0] != MA2_MAGIC &&
        g_calibration_manager.data.reserved[0] != MA3_MAGIC) || rail >= 8)
        return false;
    const float *v = &ma2_values[rail*(ma3_active ? 8 : 5)];
    /* MA3 slots are low, middle, high. Repeated pairs in single- and
     * two-segment packets naturally preserve their original behavior. */
    if (ma3_active)
    {
        if (raw > v[7])
            v += 4;
        else if (raw > v[6])
            v += 2;
    }
    *gain = v[0];
    *offset = v[1];
    return true;
}

/*==================== 5. Static private variables ====================*/
static uint8_t cal_buffer[sizeof(calibration_data_t) + 256]; // Buffer for Flash operations
static const float vi[20][2] = {
    {2000, 1500}, {1500, 1300}, {1500, 1200}, {1500, 2000}, {1500, 3000}, {1500, 3000}, {1500, 3000}, {1500, 3000}, {1500, 1550}, {1500, 1400}, {1500, 1100}, {1500, 1100}, {1500, 3000}, {1500, 3000}, {1500, 3000}, {1500, 3000}, {1500, 3000}, {1500, 3000}, {2500, 2400}, {3000, 2000}};
static const float vo[20][2] = {
    {1505.5, 4946}, {2623, 4003}, {2792.5, 5312}, {-3219, -1235.7}, {1500, 3000}, {1500, 3000}, {1500, 3000}, {1500, 3000}, {4894, 4546}, {2702, 3535.7}, {2637.6, 6000.6}, {-3115, -5796}, {1500, 3000}, {1500, 3000}, {1500, 3000}, {1500, 3000}, {1500, 3000}, {1500, 3000}, {8526, 9198}, {-18441, -14282}};

/*==================== 6. Static function declarations ====================*/
static HAL_StatusTypeDef calu_calibration_data(void);

/*==================== 7. Public function implementations ====================*/

/**
 * @brief CRC32 calculation (uses the STM32 hardware CRC)
 */
uint32_t calibration_calculate_crc32(uint8_t *data, uint32_t length)
{
    uint32_t crc_value;
    __HAL_CRC_DR_RESET(&hcrc);
    uint32_t word_count = length / 4;
    uint32_t remaining_bytes = length % 4;

    if (word_count > 0)
    {
        crc_value = HAL_CRC_Accumulate(&hcrc, (uint32_t *)data, word_count);
    }
    else
    {
        crc_value = hcrc.Instance->DR;
    }

    if (remaining_bytes > 0)
    {
        uint32_t last_word = 0;
        uint8_t *last_bytes = data + (word_count * 4);
        for (int i = 0; i < remaining_bytes; i++)
        {
            last_word |= ((uint32_t)last_bytes[i]) << (i * 8);
        }
        crc_value = HAL_CRC_Accumulate(&hcrc, &last_word, 1);
    }
    return crc_value;
}

/**
 * @brief Verify the calibration data CRC
 */
HAL_StatusTypeDef calibration_verify_crc(calibration_data_t *cal_data)
{
    uint32_t stored_crc = cal_data->crc32;
    uint32_t calc_crc = calibration_calculate_crc32((uint8_t *)cal_data, sizeof(calibration_data_t) - sizeof(uint32_t));
    if (stored_crc == calc_crc)
    {
        return HAL_OK;
    }
    else
    {
        MIPI_CMD_INFO("CRC check failed: stored=0x%08lX, calculated=0x%08lX\r\n", stored_crc, calc_crc);
        g_calibration_manager.last_error = CAL_ERROR_CRC;
        return HAL_ERROR;
    }
}

/**
 * @brief SPI Flash initialization
 */
HAL_StatusTypeDef calibration_flash_init(void)
{
    uint32_t flash_id = bsp_flash_read_id();
    g_calibration_manager.flash_id = flash_id;
    MIPI_CMD_INFO("Detected Flash ID: 0x%06lX\r\n", flash_id);
    if ((flash_id & 0xFFFFFF) == 0xEF4019)
    {
        MIPI_CMD_INFO("W25Q256JVEQ Flash detected successfully\r\n");
        return HAL_OK;
    }
    else
    {
        MIPI_CMD_INFO("Flash ID mismatch, expected: 0xEF4019, actual: 0x%06lX\r\n", flash_id);
        g_calibration_manager.last_error = CAL_ERROR_FLASH_READ;
        return HAL_ERROR;
    }
}

/**
 * @brief Set default calibration values
 */
HAL_StatusTypeDef calibration_set_defaults(void)
{
    calibration_data_t *cal = &g_calibration_manager.data;

    MIPI_CMD_INFO("Setting default calibration values...\r\n");

    // Clear the structure
    memset(cal, 0, sizeof(calibration_data_t));

    // Set header information
    cal->magic = CALIBRATION_MAGIC;
    cal->version = CALIBRATION_VERSION;
    cal->timestamp = HAL_GetTick();
    // Calibration Parameter Settings
    // calu_calibration_data();
    cal->da_data.vadj_n_gain = -5;
    cal->da_data.vadj_n_offset = -7326;

    cal->da_data.vadj_p_gain = -5.612;
    cal->da_data.vadj_p_offset = 25641;

    cal->da_data.v_level_shift_gain = -1.109;
    cal->da_data.v_level_shift_offset = 5087;
    cal->da_data.ref_freq_gain = 1;
    cal->da_data.ref_freq_offset = 0;
    cal->da_data.vcc_ref_gain = 0.2f;
    cal->da_data.vcc_ref_offset = 0.0f;
    cal->da_data.iovcc_ref_gain = 0.2f;
    cal->da_data.iovcc_ref_offset = 0.0f;
    cal->da_data.vsp_ref_gain = 0.2f;
    cal->da_data.vsp_ref_offset = 0.0f;
    cal->da_data.vsn_ref_gain = 0.2f;
    cal->da_data.vsn_ref_offset = 0.0f;
    cal->da_data.avdd_ref_gain = 0.2f;
    cal->da_data.avdd_ref_offset = 0.0f;
    cal->da_data.vdd_ref_gain = 0.2f;
    cal->da_data.vdd_ref_offset = 0.0f;
    cal->da_data.elvdd_ref_gain = 0.2f;
    cal->da_data.elvdd_ref_offset = 0.0f;
    cal->da_data.elvss_ref_gain = 0.2f;
    cal->da_data.elvss_ref_offset = 0.0f;

    cal->da_data.elvss_set_gain = 11.111f;
    cal->da_data.elvss_set_offset = -24675;
    cal->da_data.vsn_set_gain = 11.111f;
    cal->da_data.vsn_set_offset = -24675;

    cal->da_data.vcc_set_gain = -10.408;
    cal->da_data.vcc_set_offset = 22400;
    cal->da_data.iovcc_set_gain = -10.408;
    cal->da_data.iovcc_set_offset = 22400;
    cal->da_data.vsp_set_gain = -10.408;
    cal->da_data.vsp_set_offset = 22400;
    cal->da_data.avdd_set_gain = -10.408;
    cal->da_data.avdd_set_offset = 22400;
    cal->da_data.vdd_set_gain = -10.408;
    cal->da_data.vdd_set_offset = 22400;
    cal->da_data.elvdd_set_gain = -10.408;
    cal->da_data.elvdd_set_offset = 22400;

    // Default Voltage Value
    cal->vsn_last_voltage = -5000;
    cal->vsp_last_voltage = 3000;
    cal->iovcc_last_voltage = 3000;
    cal->vcc_last_voltage = 3000;
    cal->elvss_last_voltage = -5000;
    cal->elvdd_last_voltage = 3000;
    cal->vdd_last_voltage = 3000;
    cal->avdd_last_voltage = 3000;
    cal->vcc_ref_last = 1000;
    cal->iovcc_ref_last = 1000;
    cal->vsp_ref_last = 1000;
    cal->vsn_ref_last = 1000;
    cal->avdd_ref_last = 1000;
    cal->vdd_ref_last = 1000;
    cal->elvdd_ref_last = 1000;
    cal->elvss_ref_last = 1000;
    cal->v_level_shift_last = 1800;
    cal->ref_freq_last = 980;
    cal->vadj_p_last = 10000;
    cal->vadj_n_last = -10000;

    // AD Calibration Default Values
    cal->ad_data.ch0_gain[0] = 5.0f;
    cal->ad_data.ch0_offset[0] = 0.0f;
    cal->ad_data.ch0_gain[1] = 5.0f;
    cal->ad_data.ch0_offset[1] = 0.0f;
    cal->ad_data.ch0_gain[2] = -5.0f;
    cal->ad_data.ch0_offset[2] = 0.0f;
    cal->ad_data.ch0_gain[3] = -5.0f;
    cal->ad_data.ch0_offset[3] = 0.0f;
    cal->ad_data.ch0_gain[4] = 5.0f;
    cal->ad_data.ch0_offset[4] = 0.0f;
    cal->ad_data.ch0_gain[5] = 5.0f;
    cal->ad_data.ch0_offset[5] = 0.0f;
    cal->ad_data.ch0_gain[6] = 5.0f;
    cal->ad_data.ch0_offset[6] = 0.0f;
    cal->ad_data.ch0_gain[7] = 5.0f;
    cal->ad_data.ch0_offset[7] = 0.0f;

    cal->ad_data.ch1_gain[0] = 6.0f;
    cal->ad_data.ch1_offset[0] = 0.0f;
    cal->ad_data.ch1_gain[1] = 1.0f; // None
    cal->ad_data.ch1_offset[1] = 0.0f;
    cal->ad_data.ch1_gain[2] = 0.2f;
    cal->ad_data.ch1_offset[2] = 0.0f;
    cal->ad_data.ch1_gain[3] = 0.2f;
    cal->ad_data.ch1_offset[3] = 0.0f;
    cal->ad_data.ch1_gain[4] = 0.5f;
    cal->ad_data.ch1_offset[4] = 0.0f;
    cal->ad_data.ch1_gain[5] = 0.05f;
    cal->ad_data.ch1_offset[5] = 0.0f;
    cal->ad_data.ch1_gain[6] = 0.05f;
    cal->ad_data.ch1_offset[6] = 0.0f;
    cal->ad_data.ch1_gain[7] = 0.2f;
    cal->ad_data.ch1_offset[7] = 0.0f;

    cal->ad_data.ch2_gain[0] = 1.0f; // R=VoRt/(0.5-Vo) where Vo is the AD value; diode mode reads the actual voltage drop directly, must use the 4.7K resistor range
    cal->ad_data.ch2_offset[0] = 0.0f;
    cal->ad_data.ch2_gain[1] = 1.0f; // None
    cal->ad_data.ch2_offset[1] = 0.0f;
    /* 24Pin buffer adds the 2.5 V reference with unity signal gain. */
    cal->ad_data.ch2_gain[2] = 1.0f;
    cal->ad_data.ch2_offset[2] = -2.5f;
    cal->ad_data.ch2_gain[3] = 1.0f; // None
    cal->ad_data.ch2_offset[3] = 0.0f;
    cal->ad_data.ch2_gain[4] = 1.0f; // AD_V_BLAS_I
    cal->ad_data.ch2_offset[4] = 0.0f;
    cal->ad_data.ch2_gain[5] = 1.0f; // BLAS_V
    cal->ad_data.ch2_offset[5] = 0.0f;
    cal->ad_data.ch2_gain[6] = 0.099f;
    cal->ad_data.ch2_offset[6] = 0.0f;
    cal->ad_data.ch2_gain[7] = -5.0f;
    cal->ad_data.ch2_offset[7] = 0.0f;

    cal->ad_data.ch3_gain = 0.2f;
    cal->ad_data.ch3_offset = 0.0f;
    cal->ad_data.ch4_gain = 0.2f;
    cal->ad_data.ch4_offset = 0.0f;
    cal->ad_data.ch5_gain = 0.2f;
    cal->ad_data.ch5_offset = 0.0f;
    cal->ad_data.ch6_gain = 0.2f;
    cal->ad_data.ch6_offset = 0.0f;
    cal->ad_data.ch7_gain = 0.2f;
    cal->ad_data.ch7_offset = 0.0f;

    // Clear reserved fields
    memset(cal->reserved, 0, sizeof(cal->reserved));

    // Calculate and set CRC , execlude crc32 field itself
    cal->crc32 = calibration_calculate_crc32((uint8_t *)cal,
                                             sizeof(calibration_data_t) - sizeof(uint32_t));

    // Update manager status
    g_calibration_manager.is_loaded = true;
    g_calibration_manager.is_valid = true;
    g_calibration_manager.last_error = CAL_ERROR_NONE;

    return HAL_OK;
}
HAL_StatusTypeDef power_set_defaults(void)
{
    calibration_data_t *cal = &g_calibration_manager.data;

    // Calibration Parameter Settings
    // calu_calibration_data();
    cal->da_data.vadj_n_gain = -5;
    cal->da_data.vadj_n_offset = -7326;

    cal->da_data.vadj_p_gain = -5.612;
    cal->da_data.vadj_p_offset = 25641;

    cal->da_data.v_level_shift_gain = -1.109;
    cal->da_data.v_level_shift_offset = 5087;
    cal->da_data.ref_freq_gain = 1;
    cal->da_data.ref_freq_offset = 0;
    cal->da_data.vcc_ref_gain = 0.2f;
    cal->da_data.vcc_ref_offset = 0.0f;
    cal->da_data.iovcc_ref_gain = 0.2f;
    cal->da_data.iovcc_ref_offset = 0.0f;
    cal->da_data.vsp_ref_gain = 0.2f;
    cal->da_data.vsp_ref_offset = 0.0f;
    cal->da_data.vsn_ref_gain = 0.2f;
    cal->da_data.vsn_ref_offset = 0.0f;
    cal->da_data.avdd_ref_gain = 0.2f;
    cal->da_data.avdd_ref_offset = 0.0f;
    cal->da_data.vdd_ref_gain = 0.2f;
    cal->da_data.vdd_ref_offset = 0.0f;
    cal->da_data.elvdd_ref_gain = 0.2f;
    cal->da_data.elvdd_ref_offset = 0.0f;
    cal->da_data.elvss_ref_gain = 0.2f;
    cal->da_data.elvss_ref_offset = 0.0f;

    cal->vcc_ref_last = 200;
    cal->iovcc_ref_last = 200;
    cal->vsp_ref_last = 200;
    cal->vsn_ref_last = 200;
    cal->avdd_ref_last = 200;
    cal->vdd_ref_last = 200;
    cal->elvdd_ref_last = 200;
    cal->elvss_ref_last = 200;
    cal->v_level_shift_last = 1800;
    cal->ref_freq_last = 980;
    cal->vadj_p_last = 10000;
    cal->vadj_n_last = -10000;

    return HAL_OK;
}
/**
 * @brief Load calibration data from Flash
 */
HAL_StatusTypeDef calibration_load(void)
{
    calibration_data_t *cal = &g_calibration_manager.data;
    g_calibration_manager.load_attempts++;
    bsp_flash_read(cal_buffer, CALIBRATION_MAIN_ADDR, sizeof(calibration_data_t));
    memcpy(cal, cal_buffer, sizeof(calibration_data_t));
    if (cal->magic != CALIBRATION_MAGIC)
    {
        W25Q256JVEQ_ERROR("Magic number check failed: 0x%08lX (expected: 0x%08lX)\r\n", cal->magic, CALIBRATION_MAGIC);
        calibration_set_defaults();
        W25Q256JVEQ_INFO("Default calibration values have been set\r\n");
        calibration_save();
        calibration_load();
        g_calibration_manager.last_error = CAL_ERROR_MAGIC;
        return HAL_ERROR;
    }
    else
    {
        // W25Q256JVEQ_INFO("Loaded calibration data with magic number: 0x%08lX\r\n", cal->magic);
    }
    if (cal->version > CALIBRATION_MAX_VERSION)
    {
        W25Q256JVEQ_INFO("Version not compatible: %lu (max supported: %d)\r\n", cal->version, CALIBRATION_MAX_VERSION);
        g_calibration_manager.last_error = CAL_ERROR_VERSION;
        return HAL_ERROR;
    }
    if (calibration_verify_crc(cal) != HAL_OK)
    {
        W25Q256JVEQ_ERROR("CRC check failed, trying backup data\r\n");
        return calibration_restore_from_backup();
    }
    g_calibration_manager.is_loaded = true;
    g_calibration_manager.is_valid = true;
    g_calibration_manager.last_error = CAL_ERROR_NONE;
    W25Q256JVEQ_INFO("Calibration data loaded successfully (version: %lu, timestamp: %lu, CRC: 0x%08lX)\r\n",
                     cal->version, cal->timestamp, cal->crc32);
    return HAL_OK;
}

void print_all_calibration_data(void)
{
    calibration_data_t *cal = &g_calibration_manager.data;
    /* Match PC print_coefficients: physical rail order, stored float32 units. */
    const char *names[] = {"VCC", "IOVCC", "VSP", "VSN", "AVDD", "VDD", "ELVDD", "ELVSS"};
    if (ma2_loaded && cal->reserved[0] == MA3_MAGIC)
        for (unsigned i = 0; i < 8; ++i)
        {
            const float *v = &ma2_values[i*8];
            printf("[CALI] ma3 %s tiny_gain=%.9g tiny_offset=%.9g low_gain=%.9g low_offset=%.9g high_gain=%.9g high_offset=%.9g threshold1_V=%.9g threshold2_V=%.9g\r\n",
                   names[i], v[0], v[1], v[2], v[3], v[4], v[5], v[6], v[7]);
        }
    if (ma2_loaded && cal->reserved[0] == MA2_MAGIC)
        for (unsigned i = 0; i < 8; ++i)
            printf("[CALI] ma2 %s low_gain=%.9g low_offset=%.9g high_gain=%.9g high_offset=%.9g threshold_V=%.9g\r\n",
                   names[i], ma2_values[i*5], ma2_values[i*5+1], ma2_values[i*5+2], ma2_values[i*5+3], ma2_values[i*5+4]);
    const uint8_t voltage_map[] = {0, 1, 7, 3, 6, 4, 5, 2};
    const float dac[][2] = {
        {cal->da_data.vcc_set_gain, cal->da_data.vcc_set_offset},
        {cal->da_data.iovcc_set_gain, cal->da_data.iovcc_set_offset},
        {cal->da_data.vsp_set_gain, cal->da_data.vsp_set_offset},
        {cal->da_data.vsn_set_gain, cal->da_data.vsn_set_offset},
        {cal->da_data.avdd_set_gain, cal->da_data.avdd_set_offset},
        {cal->da_data.vdd_set_gain, cal->da_data.vdd_set_offset},
        {cal->da_data.elvdd_set_gain, cal->da_data.elvdd_set_offset},
        {cal->da_data.elvss_set_gain, cal->da_data.elvss_set_offset}
    };
#define CURRENT_PAIRS(suffix) { \
    {cal->ad_data.ch3_gain##suffix, cal->ad_data.ch3_offset##suffix}, \
    {cal->ad_data.ch4_gain##suffix, cal->ad_data.ch4_offset##suffix}, \
    {cal->ad_data.ch5_gain##suffix, cal->ad_data.ch5_offset##suffix}, \
    {cal->ad_data.ch6_gain##suffix, cal->ad_data.ch6_offset##suffix}, \
    {cal->ad_data.ch1_gain##suffix[7], cal->ad_data.ch1_offset##suffix[7]}, \
    {cal->ad_data.ch7_gain##suffix, cal->ad_data.ch7_offset##suffix}, \
    {cal->ad_data.ch1_gain##suffix[2], cal->ad_data.ch1_offset##suffix[2]}, \
    {cal->ad_data.ch1_gain##suffix[3], cal->ad_data.ch1_offset##suffix[3]} }
    const float currents[3][8][2] = {CURRENT_PAIRS(), CURRENT_PAIRS(_ua), CURRENT_PAIRS(_ua1)};
#undef CURRENT_PAIRS
    const char *kinds[] = {"current_ma", "current_ua", "current_ua_high"};
    printf("\r\n[CALI] Boot parameters: dac=mV, adc_v=mV/V+mV, current=A/V+A\r\n");
    for (uint8_t i = 0; i < 8; ++i)
        printf("[CALI] dac %s gain=%.9g offset=%.9g\r\n", names[i], dac[i][0], dac[i][1]);
    for (uint8_t i = 0; i < 8; ++i)
        printf("[CALI] adc_v %s gain=%.9g offset=%.9g\r\n", names[i],
               cal->ad_data.ch0_gain[voltage_map[i]], cal->ad_data.ch0_offset[voltage_map[i]]);
    for (uint8_t k = 0; k < 3; ++k)
        for (uint8_t i = 0; i < 8; ++i)
            printf("[CALI] %s %s gain=%.9g offset=%.9g\r\n", kinds[k], names[i], currents[k][i][0], currents[k][i][1]);
    M_SPI_DEBUG("\r\n==================== All Cali Value Print ====================\r\n");
    // 1. Header Info
    M_SPI_DEBUG("[Header Info]\r\n");
    M_SPI_DEBUG("  Magic:     0x%08X\r\n", cal->magic);
    M_SPI_DEBUG("  Version:   %d\r\n", cal->version);
    M_SPI_DEBUG("  Timestamp: %lu\r\n", cal->timestamp);
    M_SPI_DEBUG("  CRC32:     0x%08X\r\n", cal->crc32);
    // 2. DA Calibration - Vadj, Level Shift, Ref Freq
    M_SPI_DEBUG("\r\n[DA Data - Vadj & Level Shift & Freq]\r\n");
    M_SPI_DEBUG("  vadj_n:        gain=%.4f, offset=%.4f\r\n", cal->da_data.vadj_n_gain, cal->da_data.vadj_n_offset);
    M_SPI_DEBUG("  vadj_p:        gain=%.4f, offset=%.4f\r\n", cal->da_data.vadj_p_gain, cal->da_data.vadj_p_offset);
    M_SPI_DEBUG("  v_level_shift: gain=%.4f, offset=%.4f\r\n", cal->da_data.v_level_shift_gain, cal->da_data.v_level_shift_offset);
    M_SPI_DEBUG("  ref_freq:      gain=%.4f, offset=%.4f\r\n", cal->da_data.ref_freq_gain, cal->da_data.ref_freq_offset);
    // 3. DA Calibration - Power Refs
    M_SPI_DEBUG("\r\n[DA Data - Power Refs]\r\n");
    M_SPI_DEBUG("  VCC:    gain=%.4f, offset=%.4f\r\n", cal->da_data.vcc_ref_gain, cal->da_data.vcc_ref_offset);
    M_SPI_DEBUG("  IOVCC:  gain=%.4f, offset=%.4f\r\n", cal->da_data.iovcc_ref_gain, cal->da_data.iovcc_ref_offset);
    M_SPI_DEBUG("  VSP:    gain=%.4f, offset=%.4f\r\n", cal->da_data.vsp_ref_gain, cal->da_data.vsp_ref_offset);
    M_SPI_DEBUG("  VSN:    gain=%.4f, offset=%.4f\r\n", cal->da_data.vsn_ref_gain, cal->da_data.vsn_ref_offset);
    M_SPI_DEBUG("  AVDD:   gain=%.4f, offset=%.4f\r\n", cal->da_data.avdd_ref_gain, cal->da_data.avdd_ref_offset);
    M_SPI_DEBUG("  VDD:    gain=%.4f, offset=%.4f\r\n", cal->da_data.vdd_ref_gain, cal->da_data.vdd_ref_offset);
    M_SPI_DEBUG("  ELVDD:  gain=%.4f, offset=%.4f\r\n", cal->da_data.elvdd_ref_gain, cal->da_data.elvdd_ref_offset);
    M_SPI_DEBUG("  ELVSS:  gain=%.4f, offset=%.4f\r\n", cal->da_data.elvss_ref_gain, cal->da_data.elvss_ref_offset);
    // 4. DA Calibration - Power Sets
    M_SPI_DEBUG("\r\n[DA Data - Power Sets]\r\n");
    M_SPI_DEBUG("  ELVSS:  gain=%.4f, offset=%.4f\r\n", cal->da_data.elvss_set_gain, cal->da_data.elvss_set_offset);
    M_SPI_DEBUG("  VSN:    gain=%.4f, offset=%.4f\r\n", cal->da_data.vsn_set_gain, cal->da_data.vsn_set_offset);
    M_SPI_DEBUG("  VCC:    gain=%.4f, offset=%.4f\r\n", cal->da_data.vcc_set_gain, cal->da_data.vcc_set_offset);
    M_SPI_DEBUG("  IOVCC:  gain=%.4f, offset=%.4f\r\n", cal->da_data.iovcc_set_gain, cal->da_data.iovcc_set_offset);
    M_SPI_DEBUG("  VSP:    gain=%.4f, offset=%.4f\r\n", cal->da_data.vsp_set_gain, cal->da_data.vsp_set_offset);
    M_SPI_DEBUG("  AVDD:   gain=%.4f, offset=%.4f\r\n", cal->da_data.avdd_set_gain, cal->da_data.avdd_set_offset);
    M_SPI_DEBUG("  VDD:    gain=%.4f, offset=%.4f\r\n", cal->da_data.vdd_set_gain, cal->da_data.vdd_set_offset);
    M_SPI_DEBUG("  ELVDD:  gain=%.4f, offset=%.4f\r\n", cal->da_data.elvdd_set_gain, cal->da_data.elvdd_set_offset);
    // 5. Last Values (Voltages & Refs) - Cast to float for printing
    M_SPI_DEBUG("\r\n[Last Values]\r\n");
    M_SPI_DEBUG("  Voltages (mV): VSN=%.4f, VSP=%.4f, IOVCC=%.4f, VCC=%.4f, ELVSS=%.4f, ELVDD=%.4f, VDD=%.4f, AVDD=%.4f\r\n",
                (float)cal->vsn_last_voltage, (float)cal->vsp_last_voltage, (float)cal->iovcc_last_voltage, (float)cal->vcc_last_voltage,
                (float)cal->elvss_last_voltage, (float)cal->elvdd_last_voltage, (float)cal->vdd_last_voltage, (float)cal->avdd_last_voltage);
    M_SPI_DEBUG("  Refs: VCC=%.4f, IOVCC=%.4f, VSP=%.4f, VSN=%.4f, AVDD=%.4f, VDD=%.4f, ELVDD=%.4f, ELVSS=%.4f\r\n",
                (float)cal->vcc_ref_last, (float)cal->iovcc_ref_last, (float)cal->vsp_ref_last, (float)cal->vsn_ref_last,
                (float)cal->avdd_ref_last, (float)cal->vdd_ref_last, (float)cal->elvdd_ref_last, (float)cal->elvss_ref_last);
    M_SPI_DEBUG("  Others: v_level_shift=%.4f, ref_freq=%.4f, vadj_p=%.4f, vadj_n=%.4f\r\n",
                (float)cal->v_level_shift_last, (float)cal->ref_freq_last, (float)cal->vadj_p_last, (float)cal->vadj_n_last);
    // 6. AD Calibration - Ch0~Ch2 (Arrays)
    const char *ch0_name = "CH0 (Voltage)";
    const char *ch1_name = "CH1 (Current)";
    const char *ch2_name = "CH2 (Other)";
    M_SPI_DEBUG("\r\n[AD Data - Channel 0/1/2]\r\n");
    for (uint8_t i = 0; i < 8; i++)
    {
        M_SPI_DEBUG("  %s[%d]: gain=%.4f, offset=%.4f | ", ch0_name, i, cal->ad_data.ch0_gain[i], cal->ad_data.ch0_offset[i]);
        M_SPI_DEBUG("%s[%d]: gain=%.4f, offset=%.4f | ", ch1_name, i, cal->ad_data.ch1_gain[i], cal->ad_data.ch1_offset[i]);
        M_SPI_DEBUG("%s[%d]: gain=%.4f, offset=%.4f\r\n", ch2_name, i, cal->ad_data.ch2_gain[i], cal->ad_data.ch2_offset[i]);
    }
    // 7. AD Calibration - Ch3~Ch7 (Variables)
    M_SPI_DEBUG("\r\n[AD Data - Channel 3 to 7]\r\n");
    M_SPI_DEBUG("  CH3: gain=%.4f, offset=%.4f\r\n", cal->ad_data.ch3_gain, cal->ad_data.ch3_offset);
    M_SPI_DEBUG("  CH4: gain=%.4f, offset=%.4f\r\n", cal->ad_data.ch4_gain, cal->ad_data.ch4_offset);
    M_SPI_DEBUG("  CH5: gain=%.4f, offset=%.4f\r\n", cal->ad_data.ch5_gain, cal->ad_data.ch5_offset);
    M_SPI_DEBUG("  CH6: gain=%.4f, offset=%.4f\r\n", cal->ad_data.ch6_gain, cal->ad_data.ch6_offset);
    M_SPI_DEBUG("  CH7: gain=%.4f, offset=%.4f\r\n", cal->ad_data.ch7_gain, cal->ad_data.ch7_offset);
    M_SPI_DEBUG("========================================================\r\n");
}
/**
 * @brief Save calibration data to Flash
 */
HAL_StatusTypeDef calibration_save(void)
{
    calibration_data_t *cal = &g_calibration_manager.data;
    W25Q256JVEQ_INFO("Saving calibration data to Flash...\r\n");
    cal->timestamp = HAL_GetTick();
    cal->crc32 = calibration_calculate_crc32((uint8_t *)cal, sizeof(calibration_data_t) - sizeof(uint32_t));
    memcpy(cal_buffer, cal, sizeof(calibration_data_t));
    if (!bsp_flash_write(cal_buffer, CALIBRATION_MAIN_ADDR, sizeof(calibration_data_t)))
    {
        W25Q256JVEQ_ERROR(" Flash write failed\r\n");
        g_calibration_manager.last_error = CAL_ERROR_FLASH_WRITE;
        return HAL_ERROR;
    }
    bsp_flash_read(cal_buffer, CALIBRATION_MAIN_ADDR, sizeof(calibration_data_t));
    if (memcmp(cal_buffer, cal, sizeof(calibration_data_t)) != 0)
    {
        W25Q256JVEQ_ERROR("Flash write verification failed\r\n");
        g_calibration_manager.last_error = CAL_ERROR_FLASH_WRITE;
        return HAL_ERROR;
    }
    g_calibration_manager.save_count++;
    W25Q256JVEQ_INFO("Calibration data saved successfully (CRC: 0x%08lX, save count: %lu)\r\n",
                     cal->crc32, g_calibration_manager.save_count);
    if (calibration_backup() != HAL_OK)
    {
        W25Q256JVEQ_INFO("Backup creation failed, but main data saved\r\n");
    }
    return HAL_OK;
}

/**
 * @brief Back up calibration data
 */
HAL_StatusTypeDef calibration_backup(void)
{
    calibration_data_t *cal = &g_calibration_manager.data;
    W25Q256JVEQ_INFO("Creating calibration data backup...\r\n");
    memcpy(cal_buffer, cal, sizeof(calibration_data_t));
    if (!bsp_flash_write(cal_buffer, CALIBRATION_BACKUP1_ADDR, sizeof(calibration_data_t)))
    {
        W25Q256JVEQ_ERROR("Backup 1 write failed\r\n");
        g_calibration_manager.last_error = CAL_ERROR_BACKUP_FAILED;
        return HAL_ERROR;
    }
    return HAL_OK;
}

/**
 * @brief Restore calibration data from backup
 */
HAL_StatusTypeDef calibration_restore_from_backup(void)
{
    calibration_data_t temp_cal;
    calibration_data_t *cal = &g_calibration_manager.data;
    W25Q256JVEQ_INFO(" Restoring calibration data from backup...\r\n");
    bsp_flash_read(cal_buffer, CALIBRATION_BACKUP1_ADDR, sizeof(calibration_data_t));
    memcpy(&temp_cal, cal_buffer, sizeof(calibration_data_t));
    if (temp_cal.magic == CALIBRATION_MAGIC && calibration_verify_crc(&temp_cal) == HAL_OK)
    {
        W25Q256JVEQ_INFO(" Restored successfully from backup 1\r\n");
        memcpy(cal, &temp_cal, sizeof(calibration_data_t));
        g_calibration_manager.is_loaded = true;
        g_calibration_manager.is_valid = true;
        return calibration_save();
    }
    W25Q256JVEQ_INFO(" All backup data corrupted, using default values\r\n");
    calibration_set_defaults();
    return calibration_save();
}

/**
 * @brief Factory reset
 */
HAL_StatusTypeDef calibration_factory_reset(void)
{
    W25Q256JVEQ_INFO("Performing factory reset...\r\n");
    bsp_flash_erase_sector(CALIBRATION_MAIN_ADDR);
    bsp_flash_erase_sector(CALIBRATION_BACKUP1_ADDR);
    calibration_set_defaults();
    return calibration_save();
}

/**
 * @brief Calibration data system initialization
 */
HAL_StatusTypeDef calibration_init(void)
{
    MIPI_CMD_INFO("🚀 Initializing calibration data system...\r\n");
    memset(&g_calibration_manager, 0, sizeof(calibration_manager_t));
    if (calibration_flash_init() != HAL_OK)
    {
        W25Q256JVEQ_ERROR("Flash initialization failed\r\n");
        return HAL_ERROR;
    }
    if (calibration_load() == HAL_OK)
    {
        W25Q256JVEQ_INFO("Calibration data system initialized successfully\r\n");
        return HAL_OK;
    }
    W25Q256JVEQ_INFO("Unable to load valid calibration data, using default values\r\n");
    calibration_set_defaults();
    if (calibration_save() == HAL_OK)
    {
        W25Q256JVEQ_INFO("Default calibration data saved to Flash\r\n");
    }
    return HAL_OK;
}

/**
 * @brief Get the calibration data pointer
 */
calibration_data_t *calibration_get_data(void)
{
    if (g_calibration_manager.is_valid)
    {
        return &g_calibration_manager.data;
    }
    return NULL;
}

/**
 * @brief Calibration data validity check
 */
bool calibration_is_valid(void)
{
    return g_calibration_manager.is_valid;
}

/**
 * @brief Flash data dump (for debugging)
 */
void calibration_dump_data(uint32_t addr, uint32_t size)
{
    if (size > sizeof(cal_buffer))
    {
        size = sizeof(cal_buffer);
    }
    bsp_flash_read(cal_buffer, addr, size);
    W25Q256JVEQ_INFO("\r\n=== Flash Data Dump (Addr: 0x%08lX, Size: %lu) ===\r\n", addr, size);
    for (uint32_t i = 0; i < size; i++)
    {
        if (i % 16 == 0)
        {
            W25Q256JVEQ_INFO("\r\n%08lX: ", addr + i);
        }
        W25Q256JVEQ_INFO("%02X ", cal_buffer[i]);
    }
    W25Q256JVEQ_INFO("\r\n");
}

/**
 * @brief CRC function test
 */
void calibration_test_crc(void)
{
    W25Q256JVEQ_INFO("\r\n=== CRC Function Test ===\r\n");
    uint8_t test_data[] = "Hello W25Q256 Calibration!";
    uint32_t test_len = strlen((char *)test_data);
    uint32_t crc = calibration_calculate_crc32(test_data, test_len);
    W25Q256JVEQ_INFO("Test data: %s\r\n", test_data);
    W25Q256JVEQ_INFO("CRC32: 0x%08lX\r\n", crc);
    calibration_data_t *cal = calibration_get_data();
    if (cal)
    {
        uint32_t calc_crc = calibration_calculate_crc32((uint8_t *)cal, sizeof(calibration_data_t) - sizeof(uint32_t));
        W25Q256JVEQ_INFO("Calibration data stored CRC: 0x%08lX\r\n", cal->crc32);
        W25Q256JVEQ_INFO("Calibration data calculated CRC: 0x%08lX\r\n", calc_crc);
        W25Q256JVEQ_INFO("CRC check: %s\r\n", (calc_crc == cal->crc32) ? " Pass" : "Fail");
    }
}

/*==================== 8. Static private function implementations ====================*/

/**
 * @brief Calculate calibration parameters
 */
static HAL_StatusTypeDef calu_calibration_data(void)
{
    da_calibration_data_t *da = &g_calibration_manager.data.da_data;
    float *gain_ptr[20] = {
        &da->vcc_set_gain, &da->iovcc_set_gain, &da->vsp_set_gain, &da->vsn_set_gain,
        &da->vcc_ref_gain, &da->iovcc_ref_gain, &da->vsp_ref_gain, &da->vsn_ref_gain,
        &da->avdd_set_gain, &da->vdd_set_gain, &da->elvdd_set_gain, &da->elvss_set_gain,
        &da->avdd_ref_gain, &da->vdd_ref_gain, &da->elvdd_ref_gain, &da->elvss_ref_gain,
        &da->v_level_shift_gain, &da->ref_freq_gain, &da->vadj_p_gain, &da->vadj_n_gain};
    float *offset_ptr[20] = {
        &da->vcc_set_offset, &da->iovcc_set_offset, &da->vsp_set_offset, &da->vsn_set_offset,
        &da->vcc_ref_offset, &da->iovcc_ref_offset, &da->vsp_ref_offset, &da->vsn_ref_offset,
        &da->avdd_set_offset, &da->vdd_set_offset, &da->elvdd_set_offset, &da->elvss_set_offset,
        &da->avdd_ref_offset, &da->vdd_ref_offset, &da->elvdd_ref_offset, &da->elvss_ref_offset,
        &da->v_level_shift_offset, &da->ref_freq_offset, &da->vadj_p_offset, &da->vadj_n_offset};
    for (uint8_t i = 0; i < 20; i++)
    {
        const float vi1 = vi[i][0];
        const float vi2 = vi[i][1];
        const float vo1 = vo[i][0];
        const float vo2 = vo[i][1];
        const float dvi = vi2 - vi1;
        if (fabsf(dvi) < 1e-6f)
        {
            MIPI_CMD_INFO("calu_calibration_data: group %u invalid, vi1==vi2\r\n", i);
            return HAL_ERROR;
        }
        const float k = (vo2 - vo1) / dvi;
        const float b = vo1 - k * vi1;
        *gain_ptr[i] = k;
        *offset_ptr[i] = b;
        MIPI_CMD_INFO("calu_calibration_data: group %u, k=%.6f, b=%.2f\r\n", i, k, b);
    }
    g_calibration_manager.data.timestamp = HAL_GetTick();
    g_calibration_manager.data.crc32 = calibration_calculate_crc32(
        (uint8_t *)&g_calibration_manager.data, sizeof(calibration_data_t) - sizeof(uint32_t));
    g_calibration_manager.is_loaded = true;
    g_calibration_manager.is_valid = true;
    g_calibration_manager.last_error = CAL_ERROR_NONE;
    return HAL_OK;
}

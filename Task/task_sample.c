/*
 * task_sample.c
 *
 *  Created on: Jun 30, 2025
 *      Author: Wenxiao Han
 */
/* ==================== 1. Includes ==================== */
#include "task_sample.h"
#include "usart.h"
#include "i2c.h"
#include "spi.h"
#include "power_control.h"
#include "utils.h"
#include "bsp.h"
#include "widget_func.h"
#include "task_com.h"
#include "tim.h"
#include "bsp_mcp4728_ctl.h"
#include "boot_flag.h"
#include "math.h"
#include "bsp_power_en_sequence.h"

/* ==================== 2. Macros ==================== */
#define NORMAL_REFRESH_POWER_COUNT 8U
#define NORMAL_REFRESH_TIMEOUT_MS 1000U

/* ==================== 3. Type definitions (structs, enums, aliases) ==================== */

typedef int (*power_status_func_t)(void);
typedef int (*lim_status_func_t)(void);

/* ==================== 4. External global variables ==================== */
extern volatile uint8_t meter_com_flag;
extern uint8_t meter_rx_buf[SPI2_SLAVE_RX_LEN];
extern uint8_t meter_tx_buf[SPI2_SLAVE_TX_LEN];
extern ads1256_dev_t dev_vol;
extern __IO uint32_t uwFrequency;
extern uint8_t get_freq_flag;
extern lcd_show_t lcd_show;
extern osMutexId_t show_mutexHandle;

osThreadId_t task_sample_handle;
volatile uint8_t g_adc_sample_notify_enabled = 0U;
const osThreadAttr_t task_sample_attributes = {
    .name = "task_sample_task",
    .stack_size = 4096,
    .priority = (osPriority_t)osPriorityHigh,
};

osMutexId_t sample_mutex;
osStaticMutexDef_t sample_mutex_control_block;
const osMutexAttr_t sample_mutex_attributes = {
    .name = "show_mutex",
    .cb_mem = &sample_mutex_control_block,
    .cb_size = sizeof(sample_mutex_control_block),
};

extern void task_com_resume(void);
extern void disableTim1PWMOutput(void);
extern void disableTim2PWMOutput(void);
extern void enableTim1PWMOutput(void);
extern int Measure_Frequency_Adaptive(void);
SampleTask_S g_sample_task = {
    .cmd_type = NORMAL_LOOP_EVENT,
};
static uint8_t ads1256_ch_index = 0;
static uint8_t d_trigger_ch_index = 0;

typedef struct
{
    volatile uint8_t pending;
    volatile uint8_t type;
    volatile uint32_t sequence;
} panel_event_state_t;

static panel_event_state_t panel_event_state = {0};

typedef struct
{
    uint8_t power_id;
    uint8_t waiting;
    uint8_t saved_channels;
    uint8_t current_settled;
    uint32_t voltage_start_seq;
    uint32_t current_start_seq;
    uint32_t start_tick;
} normal_refresh_state_t;

static normal_refresh_state_t normal_refresh_state = {0};

/* ==================== 6. Static function declarations ==================== */
static void process_adc_sample_notification(uint32_t timeout_ticks);
static void normal_refresh_start(void);
static void normal_refresh_process(void);
static inline int get_VSN_status(void) { return !bsp_d_trigger_get_channel_state(&d_3, 1); }
static inline int get_ELVSS_status(void) { return !bsp_d_trigger_get_channel_state(&d_3, 0); }
static inline int get_ELVDD_status(void) { return bsp_d_trigger_get_channel_state(&d_3, 2); }
static inline int get_VDD_status(void) { return bsp_d_trigger_get_channel_state(&d_3, 3); }
static inline int get_AVDD_status(void) { return bsp_d_trigger_get_channel_state(&d_3, 4); }
static inline int get_VSP_status(void) { return bsp_d_trigger_get_channel_state(&d_3, 5); }
static inline int get_IOVCC_status(void) { return bsp_d_trigger_get_channel_state(&d_3, 6); }
static inline int get_VCC_status(void) { return bsp_d_trigger_get_channel_state(&d_3, 7); }

static inline int get_VCC_lim_status(void) { return bsp_d_trigger_get_channel_state(&d_2, VCC_RLY); }
static inline int get_IOVCC_lim_status(void) { return bsp_d_trigger_get_channel_state(&d_2, IOVCC_RLY); }
static inline int get_VSP_lim_status(void) { return bsp_d_trigger_get_channel_state(&d_2, VSP_RLY); }
static inline int get_VSN_lim_status(void) { return bsp_d_trigger_get_channel_state(&d_2, VSN_RLY); }
static inline int get_AVDD_lim_status(void) { return bsp_d_trigger_get_channel_state(&d_2, AVDD_RLY); }
static inline int get_VDD_lim_status(void) { return bsp_d_trigger_get_channel_state(&d_2, VDD_RLY); }
static inline int get_ELVDD_lim_status(void) { return bsp_d_trigger_get_channel_state(&d_2, ELVDD_RLY); }
static inline int get_ELVSS_lim_status(void) { return bsp_d_trigger_get_channel_state(&d_2, ELVSS_RLY); }

static power_status_func_t power_enable_status[8] = {
    get_VCC_status,
    get_IOVCC_status,
    get_VSP_status,
    get_VSN_status,
    get_AVDD_status,
    get_VDD_status,
    get_ELVDD_status,
    get_ELVSS_status};
static lim_status_func_t lim_gear_status[8] = {
    get_VCC_lim_status,
    get_IOVCC_lim_status,
    get_VSP_lim_status,
    get_VSN_lim_status,
    get_AVDD_lim_status,
    get_VDD_lim_status,
    get_ELVDD_lim_status,
    get_ELVSS_lim_status};

// 0xff: no secondary d_trigger channel selection needed
const uint8_t sample_cur_map[11][2] = {
    {3, 0xff}, // power:0,VCC → ch_index, d_trigger_ch_index
    {4, 0xff}, // power:1,IOVCC → ch_index, d_trigger_ch_index
    {5, 0xff}, // power:2,VSP → ch_index, d_trigger_ch_index
    {6, 0xff}, // power:3,VSN → ch_index, d_trigger_ch_index
    {1, 7},    // power:4,AVDD → ch_index, d_trigger_ch_index
    {7, 0xff}, // power:5,VDD → ch_index, d_trigger_ch_index
    {1, 2},    // power:6,ELVDD → ch_index, d_trigger_ch_index
    {1, 3},    // power:7,ELVSS → ch_index, d_trigger_ch_index
    {1, 4},    // power:8,AD_I_BLAS_I → ch_index, d_trigger_ch_index
    {1, 5},    // power:9,AD_I_BLAS_V → ch_index, d_trigger_ch_index
    {1, 6},    // power:10,AD_I_BL → ch_index, d_trigger_ch_index
};
const uint8_t sample_vol_map[15][2] = {
    {0, 0}, // power:0,VCC → ch_index, d_trigger_ch_index
    {0, 1}, // power:1,IOVCC → ch_index, d_trigger_ch_index
    {0, 7}, // power:2,VSP → ch_index, d_trigger_ch_index
    {0, 3}, // power:3,VSN → ch_index, d_trigger_ch_index
    {0, 6}, // power:4,AVDD → ch_index, d_trigger_ch_index
    {0, 4}, // power:5,VDD → ch_index, d_trigger_ch_index
    {0, 5}, // power:6,ELVDD → ch_index, d_trigger_ch_index
    {0, 2}, // power:7,ELVSS → ch_index, d_trigger_ch_index
    {1, 0}, // power:8,AD_V_V+ADJ → ch_index, d_trigger_ch_index
    {2, 0}, // power:9,AD_R&D → ch_index, d_trigger_ch_index
    {2, 2}, // power:10,AD_24PinV → ch_index, d_trigger_ch_index
    {2, 4}, // power:11,AD_V_BLAS_I → ch_index, d_trigger_ch_index
    {2, 5}, // power:12,BLAS_V → ch_index, d_trigger_ch_index
    {2, 6}, // power:13,AD_V_BL → ch_index, d_trigger_ch_index
    {2, 7}, // power:14,AD_V_V-ADJ → ch_index, d_trigger_ch_index
};
static void normal_refresh_release(void)
{
    if (!normal_refresh_state.waiting) return;
    HAL_NVIC_DisableIRQ(EXTI2_IRQn);
    dev_vol.channel_en = normal_refresh_state.saved_channels;
    normal_refresh_state.waiting = 0U;
    HAL_NVIC_EnableIRQ(EXTI2_IRQn);
}

static void normal_refresh_start(void)
{
#if defined(ADC_TEST_AVDD_ONLY)
    /* No display scan may interrupt the continuous current diagnostic. */
    normal_refresh_state.waiting = 0U;
    return;
#endif
    const uint8_t power_id = normal_refresh_state.power_id;
    if (!power_enable_status[power_id]())
    {
        if (osMutexAcquire(show_mutexHandle, 20U) != osOK) return;
        lcd_show.voltage[power_id] = 0.0f;
        lcd_show.current[power_id] = 0.0f;
        osMutexRelease(show_mutexHandle);
        normal_refresh_state.power_id = (power_id + 1U) % NORMAL_REFRESH_POWER_COUNT;
        return;
    }
    const uint8_t voltage_channel = sample_vol_map[power_id][0];
    const uint8_t voltage_mux = sample_vol_map[power_id][1];
    const uint8_t current_channel = sample_cur_map[power_id][0];
    const uint8_t current_mux = sample_cur_map[power_id][1];

    /* Keep the ADC ISR from publishing a sample between recording the start
     * sequence and changing the external analog MUX. */
    HAL_NVIC_DisableIRQ(EXTI2_IRQn);
    normal_refresh_state.saved_channels = dev_vol.channel_en;
    if (dev_vol.channel_en != 0U)
        dev_vol.channel_en = (uint8_t)((1U << voltage_channel) | (1U << current_channel));
    normal_refresh_state.voltage_start_seq = sample_update_seq[voltage_channel];
    normal_refresh_state.current_start_seq = sample_update_seq[current_channel];

    if (voltage_channel == 0U && voltage_mux != 0xffU)
        bsp_ads1256_ch0_select((AI0_INDEX)voltage_mux);
    else if (voltage_channel == 1U && voltage_mux != 0xffU)
        bsp_ads1256_ch1_select((AI1_INDEX)voltage_mux);
    else if (voltage_channel == 2U && voltage_mux != 0xffU)
        bsp_ads1256_ch2_select((AI2_INDEX)voltage_mux);

    if (current_channel == 0U && current_mux != 0xffU)
        bsp_ads1256_ch0_select((AI0_INDEX)current_mux);
    else if (current_channel == 1U && current_mux != 0xffU)
        bsp_ads1256_ch1_select((AI1_INDEX)current_mux);
    else if (current_channel == 2U && current_mux != 0xffU)
        bsp_ads1256_ch2_select((AI2_INDEX)current_mux);

    HAL_NVIC_EnableIRQ(EXTI2_IRQn);

    normal_refresh_state.start_tick = HAL_GetTick();
    normal_refresh_state.current_settled = 0U;
    normal_refresh_state.waiting = 1U;
}

static void normal_refresh_process(void)
{
#if defined(ADC_TEST_AVDD_ONLY)
    sample_data_cali();
    if (osMutexAcquire(show_mutexHandle, 20U) == osOK) {
        for (uint8_t i = 0; i < 8U; ++i) {
            lcd_show.voltage[i] = 0.0f;
            lcd_show.current[i] = 0.0f;
        }
        if (latest_sample_ch_sel[1] == 7U && get_AVDD_status())
            lcd_show.current[4] = latest_sample_data[1];
        osMutexRelease(show_mutexHandle);
    }
    return;
#endif
    if (normal_refresh_state.waiting == 0U)
    {
        normal_refresh_start();
        return;
    }

    const uint8_t power_id = normal_refresh_state.power_id;
    const uint8_t voltage_channel = sample_vol_map[power_id][0];
    const uint8_t voltage_mux = sample_vol_map[power_id][1];
    const uint8_t current_channel = sample_cur_map[power_id][0];
    const uint8_t current_mux = sample_cur_map[power_id][1];

    /* Exclude current results published during the display settling window.
     * Keep the task responsive while waiting, then require a fresh result. */
    if (!normal_refresh_state.current_settled)
    {
        if ((uint32_t)(HAL_GetTick() - normal_refresh_state.start_tick) < 50U)
            return;
        normal_refresh_state.current_start_seq = sample_update_seq[current_channel];
        normal_refresh_state.current_settled = 1U;
    }

    /* CH0/CH1 MUX epoch checks in the ISR discard in-flight conversions
     * and restart the filter before publishing the new selection. */
    const uint32_t voltage_required_updates = voltage_mux != 0xffU ? 1U : 1U;
    const uint32_t current_required_updates = current_mux != 0xffU ? 1U : 1U;
    const bool voltage_ready =
        (uint32_t)(sample_update_seq[voltage_channel] - normal_refresh_state.voltage_start_seq) >= voltage_required_updates &&
        (voltage_mux == 0xffU || latest_sample_ch_sel[voltage_channel] == voltage_mux);
    const bool current_ready =
        (uint32_t)(sample_update_seq[current_channel] - normal_refresh_state.current_start_seq) >= current_required_updates &&
        (current_mux == 0xffU || latest_sample_ch_sel[current_channel] == current_mux);

    if (!voltage_ready || !current_ready)
    {
        if ((HAL_GetTick() - normal_refresh_state.start_tick) >= NORMAL_REFRESH_TIMEOUT_MS)
        {
            /* One unavailable/mismatched MUX input must not stop all eight
             * display channels from being refreshed forever. */
            normal_refresh_state.power_id = (power_id + 1U) % NORMAL_REFRESH_POWER_COUNT;
            normal_refresh_release();
        }
        return;
    }

    /* Ensure the newest raw samples have been calibrated before displaying. */
    sample_data_cali();

    const bool power_enabled = power_enable_status[power_id]() != 0;
    if (osMutexAcquire(show_mutexHandle, 20U) != osOK)
        return;

    lcd_show.voltage[power_id] = power_enabled ? latest_sample_data[voltage_channel] : 0.0f;
    lcd_show.current[power_id] = power_enabled ? latest_sample_data[current_channel] : 0.0f;
    osMutexRelease(show_mutexHandle);

    normal_refresh_state.power_id = (power_id + 1U) % NORMAL_REFRESH_POWER_COUNT;
    normal_refresh_release();
}

static void process_adc_sample_notification(uint32_t timeout_ticks)
{
    const uint32_t flags = osThreadFlagsWait(ADC_SAMPLE_READY_FLAG, osFlagsWaitAny, timeout_ticks);
    if ((flags & osFlagsError) == 0U && (flags & ADC_SAMPLE_READY_FLAG) != 0U)
        sample_data_cali();
}

/* ==================== 7. Public function implementations ==================== */
void task_sample_run(void *argument)
{
    (void)argument;
#if defined(ADC_TEST_AVDD_ONLY)
    HAL_NVIC_DisableIRQ(EXTI2_IRQn);
    bsp_ads1256_ch1_select((AI1_INDEX)7);
    dev_vol.channel_en = (1U << 1);
    HAL_NVIC_EnableIRQ(EXTI2_IRQn);
#endif
    g_adc_sample_notify_enabled = 1U;
    sample_data_cali();

    uint32_t t0 = 0;
    uint32_t t_temp_start = 0;
    uint32_t t_temp_end = 0;
    uint8_t power_id = 0;
    uint8_t en = 0;
    float ref_freq_vol = 3300;
    float_bytes_t float_bytes = {0};
    uint8_t pin_n = 0;
    uint8_t pin_p = 0;
    uint8_t pin_num = 0;
    uint8_t usr_idx = 0;
    // Mapping from the user-provided set-voltage index to the DAC channel index; 5 DACs with 20 channels in total
    static const uint8_t power_order[20] = {0, 1, 2, 3, 8, 9, 10, 11, 4, 5, 6, 7, 12, 13, 14, 15, 16, 17, 18, 19};

    for (;;)
    {
        process_adc_sample_notification(0U);
        if (g_sample_task.cmd_type != NORMAL_LOOP_EVENT)
        {
            /* Finish the in-flight display acquisition before serving a
             * command. Advance one rail even under continuous requests.
             * Its existing timeout bounds this wait. */
            if (!normal_refresh_state.waiting)
                normal_refresh_start();
            while (normal_refresh_state.waiting)
            {
                process_adc_sample_notification(1U);
                normal_refresh_process();
                osDelay(1);
            }
        }

        /* Display and commands share 10 SPS and fixed PGA x1. */
        const uint8_t precision = 1U;
        dev_vol.precision_requested = precision;
        if (dev_vol.precision_applied != precision)
        {
            normal_refresh_state.waiting = 0U;
            const uint32_t mode_start = HAL_GetTick();
            while (dev_vol.precision_applied != precision && !dev_vol.fault &&
                   HAL_GetTick() - mode_start < 2000U)
                osDelay(1);
            if (dev_vol.precision_applied != precision || dev_vol.fault)
            {
                if (g_sample_task.cmd_type != NORMAL_LOOP_EVENT)
                {
                    meter_tx_buf[2] = POWER_CMD_STATUS_TIMEOUT;
                    task_com_resume();
                    g_sample_task.cmd_type = NORMAL_LOOP_EVENT;
                }
                osDelay(5);
                continue;
            }
        }

        switch (g_sample_task.cmd_type)
        {
        case NORMAL_LOOP_EVENT:
            normal_refresh_process();
            osDelay(5);
            break;
        case SET_NETWORK_INFO:
        {
            const uint8_t network_state = meter_rx_buf[2];
            const uint8_t ipv4[4] = {
                meter_rx_buf[4], meter_rx_buf[5],
                meter_rx_buf[6], meter_rx_buf[7]};

            if (network_state <= NETWORK_STATE_FAILED)
            {
                ui_set_network_info(&lcd_show, network_state, ipv4);
                meter_tx_buf[2] = POWER_CMD_STATUS_SUCCESS;
            }
            else
            {
                meter_tx_buf[2] = POWER_CMD_STATUS_FAILED;
            }
            task_com_resume();
            g_sample_task.cmd_type = NORMAL_LOOP_EVENT;
            break;
        }
        case GET_PANEL_EVENT:
        {
            uint8_t event_type;
            uint32_t event_sequence;

            taskENTER_CRITICAL();
            event_type = panel_event_state.pending ? panel_event_state.type : PANEL_EVENT_NONE;
            event_sequence = panel_event_state.sequence;
            taskEXIT_CRITICAL();

            meter_tx_buf[2] = POWER_CMD_STATUS_SUCCESS;
            meter_tx_buf[3] = event_type;
            memcpy(&meter_tx_buf[4], &event_sequence, sizeof(event_sequence));
            meter_tx_buf[8] = 0x57U; /* Network-panel protocol capability marker */
            task_com_resume();
            g_sample_task.cmd_type = NORMAL_LOOP_EVENT;
            break;
        }
        case ACK_PANEL_EVENT:
        {
            uint32_t acknowledged_sequence = 0U;
            uint8_t acknowledged = 0U;
            memcpy(&acknowledged_sequence, &meter_rx_buf[2], sizeof(acknowledged_sequence));

            taskENTER_CRITICAL();
            if (panel_event_state.pending &&
                panel_event_state.sequence == acknowledged_sequence)
            {
                panel_event_state.pending = 0U;
                panel_event_state.type = PANEL_EVENT_NONE;
                acknowledged = 1U;
            }
            taskEXIT_CRITICAL();

            meter_tx_buf[2] = acknowledged ? POWER_CMD_STATUS_SUCCESS : POWER_CMD_STATUS_FAILED;
            task_com_resume();
            g_sample_task.cmd_type = NORMAL_LOOP_EVENT;
            break;
        }
        case SET_BACKLIGHT_PWM:
        {
            uint32_t frequency, clock = 0;
            uint16_t duty, divider = 0, period = 0, high = 0;
            memcpy(&frequency, &meter_rx_buf[3], 4);
            memcpy(&duty, &meter_rx_buf[7], 2);
            meter_tx_buf[2] = bsp_backlight_pwm(meter_rx_buf[2], frequency, duty,
                &clock, &divider, &period, &high) == HAL_OK ? POWER_CMD_STATUS_SUCCESS : POWER_CMD_STATUS_FAILED;
            meter_tx_buf[3] = 'P'; meter_tx_buf[4] = 'W'; meter_tx_buf[5] = 1;
            meter_tx_buf[6] = meter_rx_buf[2];
            memcpy(&meter_tx_buf[7], &clock, 4);
            memcpy(&meter_tx_buf[11], &divider, 2);
            memcpy(&meter_tx_buf[13], &period, 2);
            memcpy(&meter_tx_buf[15], &high, 2);
            task_com_resume();
            break;
        }
        case GET_MCU_ID:
        {
            const uint32_t identity[4] = {
                HAL_GetUIDw0(), HAL_GetUIDw1(), HAL_GetUIDw2(), DBGMCU->IDCODE
            };
            meter_tx_buf[2] = POWER_CMD_STATUS_SUCCESS;
            meter_tx_buf[3] = 'I';
            meter_tx_buf[4] = 'D';
            meter_tx_buf[5] = 1U;
            memcpy(&meter_tx_buf[6], identity, sizeof(identity));
            task_com_resume();
            break;
        }
        case GET_ID:
            meter_rx_buf[2] = id; // 1,2,3,4:bit1~4
            task_com_resume();
            g_sample_task.cmd_type = NORMAL_LOOP_EVENT;
            break;
        case enable_lim:
            uint8_t lim_status = meter_rx_buf[2];
            bsp_lim_rst_set(lim_status);
            meter_tx_buf[2] = (bsp_lim_is_enabled() == (lim_status != 0U)) ?
                              POWER_CMD_STATUS_SUCCESS : POWER_CMD_STATUS_FAILED;
            g_sample_task.cmd_type = NORMAL_LOOP_EVENT;
            task_com_resume();
            break;
        case GET_SW_VERSION:
        {
            extern uint8_t boot_crc[4];
            memcpy(&meter_tx_buf[3], sw_version, sizeof(sw_version));
            memcpy(&meter_tx_buf[7], "CRC1", 4);
            memcpy(&meter_tx_buf[11], boot_crc, 4);
            meter_tx_buf[2] = g_sample_task.cmd_status;
            task_com_resume();
            break;
        }
        case SET_FIRMWARE_IDENTITY:
        {
            const uint8_t slot = meter_rx_buf[2];
            meter_tx_buf[2] = POWER_CMD_STATUS_FAILED;
            if (slot < 4U && meter_rx_buf[3] <= 1U && osMutexAcquire(show_mutexHandle, 100U) == osOK) {
                memcpy(lcd_show.firmware_version[slot], &meter_rx_buf[4], 20);
                lcd_show.firmware_version[slot][20] = '\0';
                memcpy(lcd_show.firmware_checksum[slot], &meter_rx_buf[24], 32);
                lcd_show.firmware_valid[slot] = meter_rx_buf[3];
                if (slot == 3U) lcd_show.firmware_page_requested = 1U;
                osMutexRelease(show_mutexHandle);
                meter_tx_buf[2] = POWER_CMD_STATUS_SUCCESS;
            }
            task_com_resume();
            break;
        }
        case VOL_SET:
        case LIM_SET:
            // Parse the data
            g_sample_task.set_power_data_frame.frame_header = meter_rx_buf[0];
            g_sample_task.set_power_data_frame.cmd_type = meter_rx_buf[1];
            g_sample_task.set_power_data_frame.power_id = meter_rx_buf[2];
            // Parse the float value
            memcpy(&float_bytes, &meter_rx_buf[3], sizeof(float_bytes));
            memcpy(g_sample_task.set_power_data_frame.value.bytes, float_bytes.b, sizeof(float_bytes.b));
            // Map the user-provided index to the DAC channel index
            g_sample_task.set_power_data_frame.power_id = power_order[g_sample_task.set_power_data_frame.power_id];
            // Map the user-provided index to the DAC channel index
            uint8_t lim_idx = 0;
            if (3 < g_sample_task.set_power_data_frame.power_id && g_sample_task.set_power_data_frame.power_id < 8)
            {
                lim_idx = g_sample_task.set_power_data_frame.power_id - 4;
                lcd_show.threshold[lim_idx] = float_bytes.f;
                // printf("lcd_show.threshold[%d]:%f", lim_idx, lcd_show.threshold[lim_idx]);
            }
            if (11 < g_sample_task.set_power_data_frame.power_id && g_sample_task.set_power_data_frame.power_id < 16)
            {
                lim_idx = g_sample_task.set_power_data_frame.power_id - 8;
                lcd_show.threshold[lim_idx] = float_bytes.f;
            }

            M_SPI_DEBUG("set_power_data_frame.power_id:%x\r\n", g_sample_task.set_power_data_frame.power_id);
            M_SPI_DEBUG("set_power_data_frame.value.bytes:%02X %02X %02X %02X\r\n",
                        float_bytes.b[0], float_bytes.b[1], float_bytes.b[2], float_bytes.b[3]);
            M_SPI_DEBUG("set_power_data_frame.value.float_value:%f\r\n", float_bytes.f);

            *(dac_config_table[g_sample_task.set_power_data_frame.power_id].last_voltage) = float_bytes.f;

            bsp_cali_and_set_power(g_sample_task.set_power_data_frame.power_id);
            calibration_save();
            meter_tx_buf[2] = g_sample_task.cmd_status;
            task_com_resume();
            g_sample_task.cmd_type = NORMAL_LOOP_EVENT;
            break;
        case SET_ALL_POWER_VOLTAGE:
            g_sample_task.set_power_data_frame.frame_header = meter_rx_buf[0];
            g_sample_task.set_power_data_frame.cmd_type = meter_rx_buf[1];
            for (uint8_t i = 0; i < 8; i++)
            {
                g_sample_task.set_power_data_frame.power_id = i;
                memcpy(&float_bytes, &meter_rx_buf[2 + i * sizeof(float_bytes)], sizeof(float_bytes));
                memcpy(g_sample_task.set_power_data_frame.value.bytes, float_bytes.b, sizeof(float_bytes.b));
                g_sample_task.set_power_data_frame.power_id = power_order[g_sample_task.set_power_data_frame.power_id];

                *(dac_config_table[g_sample_task.set_power_data_frame.power_id].last_voltage) = float_bytes.f;
            }
            // Load all targets first so VADJ uses the maximum of the full batch.
            for (uint8_t i = 0; i < 8; i++)
            {
                g_sample_task.set_power_data_frame.power_id = power_order[i];
                bsp_cali_and_set_power(g_sample_task.set_power_data_frame.power_id);
            }
            calibration_save();
            meter_tx_buf[2] = g_sample_task.cmd_status;
            task_com_resume();
            g_sample_task.cmd_type = NORMAL_LOOP_EVENT;
            break;
        case SET_ALL_CURRENT_LIMIT:
        {
            float targets[8];
            uint8_t valid = 1;
            for (uint8_t n = 0; n < 8; ++n)
            {
                memcpy(&targets[n], &meter_rx_buf[2 + 4 * n], 4);
                if (!isfinite(targets[n]) || targets[n] < 0) valid = 0;
            }
            if (valid)
            {
                for (uint8_t n = 0; n < 8; ++n)
                {
                    uint8_t dac = power_order[n + 8];
                    *(dac_config_table[dac].last_voltage) = targets[n];
                    lcd_show.threshold[n] = targets[n];
                    bsp_cali_and_set_power(dac);
                }
                calibration_save();
            }
            meter_tx_buf[2] = valid ? POWER_CMD_STATUS_SUCCESS : POWER_CMD_STATUS_FAILED;
            g_sample_task.cmd_type = NORMAL_LOOP_EVENT;
            task_com_resume();
            break;
        }
        case SET_POWER_DISABLE_SEQUENCE:
        case SET_POWER_EN_SEQUENCE:
        {
            power_en_seq_report_t report;
            power_en_seq_result_t result = bsp_power_en_sequence_execute(
                meter_rx_buf, SPI2_SLAVE_RX_LEN, &report);
            meter_tx_buf[2] = result == POWER_EN_SEQ_OK ? 0 : 1;
            meter_tx_buf[3] = (uint8_t)result;
            meter_tx_buf[4] = report.executed_count;
            meter_tx_buf[5] = report.final_user_mask;
            meter_tx_buf[6] = report.final_state_valid;
            memcpy(&meter_tx_buf[7], &report.max_lateness_us, 4);
            if (report.final_state_valid)
            {
                for (uint8_t n = 0; n < 8; ++n)
                    g_sample_task.power_switch[n] = (report.final_user_mask >> n) & 1U;
            }
            g_sample_task.cmd_type = NORMAL_LOOP_EVENT;
            task_com_resume();
            break;
        }
        case ALL_POWER_EN:
        {
            /* One timer event writes all eight latch outputs on one edge. */
            uint8_t frame[9] = {0xA0, 0x2B, 1, 1, 0, 0, 0, 0, 0};
            uint8_t valid = 1;
            for (uint8_t n = 0; n < 8; ++n) {
                if (meter_rx_buf[n + 2] > 1) valid = 0;
                frame[8] |= (meter_rx_buf[n + 2] & 1U) << n;
            }
            power_en_seq_report_t report;
            power_en_seq_result_t result = POWER_EN_SEQ_BAD_FORMAT;
            if (valid) result = bsp_power_en_sequence_execute(frame, sizeof(frame), &report);
            if (valid && report.final_state_valid)
                for (uint8_t n = 0; n < 8; ++n)
                    g_sample_task.power_switch[n] = (report.final_user_mask >> n) & 1U;
            meter_tx_buf[2] = result == POWER_EN_SEQ_OK ? POWER_CMD_STATUS_SUCCESS : POWER_CMD_STATUS_FAILED;
            g_sample_task.cmd_type = NORMAL_LOOP_EVENT;
            task_com_resume();
            break;
        }
        case SINGLE_POWER_EN:
            if (meter_rx_buf[2] >= 20U) /* power_order has 20 entries */
            {
                M_SPI_DEBUG("SINGLE_POWER_EN: invalid index %d\r\n", meter_rx_buf[2]);
                meter_tx_buf[2] = POWER_CMD_STATUS_FAILED;
                task_com_resume();
                g_sample_task.cmd_type = NORMAL_LOOP_EVENT;
                break;
            }
            power_id = power_order[meter_rx_buf[2]];
            en = meter_rx_buf[3];
            if (en == 0x01)
                bsp_power_single_enable(power_id);
            else
                bsp_power_single_disable(power_id);
            M_SPI_DEBUG("power_id: %d, en: %d\r\n", power_id, en);
            /* power_enable_status only covers the 8 power rails; the
               measurement channels (power_id >= 8) are always enabled */
            M_SPI_DEBUG("power_on: %d\r\n",
                        (uint8_t)((power_id < 8U) ? power_enable_status[power_id]() : 1));

            task_com_resume();
            g_sample_task.cmd_type = NORMAL_LOOP_EVENT;
            break;
        case SINGLE_VOL_GET:
            usr_idx = meter_rx_buf[2];
            M_SPI_DEBUG("usr_idx: %d\r\n", usr_idx);

            if (usr_idx >= 15U) /* sample_vol_map has 15 rows */
            {
                M_SPI_DEBUG("SINGLE_VOL_GET: invalid index %d\r\n", usr_idx);
                meter_tx_buf[2] = POWER_CMD_STATUS_FAILED;
                task_com_resume();
                g_sample_task.cmd_type = NORMAL_LOOP_EVENT;
                break;
            }
            if (usr_idx < 8U)
            {
                if (!power_enable_status[usr_idx]())
                {
                    M_SPI_DEBUG("usr_idx:%d not enable,break\r\n", usr_idx);
                    memset(&meter_tx_buf[3], 0, sizeof(float));
                    meter_tx_buf[2] = POWER_CMD_STATUS_SUCCESS;
                    task_com_resume();
                    g_sample_task.cmd_type = NORMAL_LOOP_EVENT;
                    break;
                }
            }
            if (!meter_wait_v_c_ready(usr_idx, 0))
            {
                bsp_close_24pin_channel();
                bsp_close_40pin_channel();
                meter_tx_buf[2] = POWER_CMD_STATUS_TIMEOUT;
                task_com_resume();
                g_sample_task.cmd_type = NORMAL_LOOP_EVENT;
                break;
            }
            // After measuring the 24-pin and 40-pin paths, close their channels to avoid interference
            if (usr_idx == 10)
                bsp_close_24pin_channel();
            if (usr_idx == 9)
                bsp_close_40pin_channel();

            M_SPI_DEBUG("ads1256_ch_index: %d, d_trigger_ch_index: %d, latest_sample_ch_sel: %d\r\n", ads1256_ch_index, d_trigger_ch_index, latest_sample_ch_sel[ads1256_ch_index]);
            memcpy(&meter_tx_buf[3], (const void *)&latest_sample_data[ads1256_ch_index], sizeof(float));
            M_SPI_DEBUG("SINGLE_VOL_GET: channel %d, voltage %f\r\n", ads1256_ch_index, latest_sample_data[ads1256_ch_index]);
            M_SPI_DEBUG("latest_sample_raw_data: %f\r\n", latest_sample_raw_data[ads1256_ch_index]);
            task_com_resume();
            g_sample_task.cmd_type = NORMAL_LOOP_EVENT;
            break;
        case SINGLE_CUR_GET:
            usr_idx = meter_rx_buf[2];
            if (usr_idx >= 11U) /* sample_cur_map has 11 rows */
            {
                M_SPI_DEBUG("SINGLE_CUR_GET: invalid index %d\r\n", usr_idx);
                meter_tx_buf[2] = POWER_CMD_STATUS_FAILED;
                task_com_resume();
                g_sample_task.cmd_type = NORMAL_LOOP_EVENT;
                break;
            }
            /* Match voltage reads: disabled power rails report zero immediately. */
            if (usr_idx < 8U && !power_enable_status[usr_idx]())
            {
                meter_tx_buf[2] = POWER_CMD_STATUS_SUCCESS;
                memset(&meter_tx_buf[3], 0, sizeof(float));
                task_com_resume();
                g_sample_task.cmd_type = NORMAL_LOOP_EVENT;
                break;
            }
            if (!meter_wait_v_c_ready(usr_idx, 1))
            {
                meter_tx_buf[2] = POWER_CMD_STATUS_TIMEOUT;
                task_com_resume();
                g_sample_task.cmd_type = NORMAL_LOOP_EVENT;
                break;
            }

            M_SPI_INFO("ads1256_ch_index: %d, d_trigger_ch_index: %d, latest_sample_ch_sel: %d\r\n", ads1256_ch_index, d_trigger_ch_index, latest_sample_ch_sel[ads1256_ch_index]);

            memcpy(&meter_tx_buf[3], (const void *)&latest_sample_data[ads1256_ch_index], sizeof(float));

            M_SPI_DEBUG("SINGLE_CUR_GET: channel %d, current %f\r\n", ads1256_ch_index, latest_sample_data[ads1256_ch_index]);
            M_SPI_DEBUG("latest_sample_raw_data: %f\r\n", latest_sample_raw_data[ads1256_ch_index]);

            task_com_resume();
            g_sample_task.cmd_type = NORMAL_LOOP_EVENT;
            break;
        case GET_FREQUENCY:
        {
            uint8_t te = meter_rx_buf[6];
            memcpy(&ref_freq_vol, &meter_rx_buf[2], sizeof(float));
            if ((te != 1 && te != 2) || !isfinite(ref_freq_vol) ||
                ref_freq_vol <= 0.0f || ref_freq_vol > 8190.0f)
            {
                float invalid_freq = 0.0f;
                meter_tx_buf[2] = POWER_CMD_STATUS_FAILED;
                memcpy(&meter_tx_buf[3], &invalid_freq, sizeof(float));
                float invalid_duty = NAN;
                memcpy(&meter_tx_buf[7], &invalid_duty, sizeof(float));
                meter_tx_buf[11] = 2;
                meter_tx_buf[12] = 0xD1; // Extended frequency response version.
                task_com_resume();
                g_sample_task.cmd_type = NORMAL_LOOP_EVENT;
                break;
            }
            // Configure the comparator reference before opening the TE channel.
            g_sample_task.cmd_status = POWER_CMD_STATUS_SUCCESS;
            bsp_sel_test_freq_ch(te, 0);
            M_SPI_DEBUG("%f\r\n", ref_freq_vol);

            g_calibration_manager.data.ref_freq_last = ref_freq_vol / 2;
            bsp_cali_and_set_power(17);
            bsp_sel_test_freq_ch(te, 1);
            get_freq_flag = 0;
            // Count input edges over a measured interval.
            if (Measure_Frequency_Gated() != 0)
            {
                g_sample_task.cmd_status = POWER_CMD_STATUS_TIMEOUT;
                M_SPI_INFO("GET_FREQ timeout\r\n");
            }

            // Close the TE channel
            bsp_sel_test_freq_ch(te, 0);
            meter_tx_buf[2] = g_sample_task.cmd_status;
            M_SPI_DEBUG("Result: Freq: %lu Hz\n", uwFrequency);
            float freq_f = measured_frequency_hz;
            M_SPI_DEBUG("freq_f: %f\r\n", freq_f);
            memcpy(&meter_tx_buf[3], &freq_f, sizeof(float));
            memcpy(&meter_tx_buf[7], &measured_duty_percent, sizeof(float));
            meter_tx_buf[11] = measured_duty_status;
            meter_tx_buf[12] = 0xD1;
            task_com_resume();
            g_sample_task.cmd_type = NORMAL_LOOP_EVENT;
            break;
        }
        // Gear, timing, and algorithm must stay consistent with the 4.0 sampling board
        case GET_RESISTANCE:
        case GET_DIODE:
        {
            const bool diode = g_sample_task.cmd_type == GET_DIODE;
            float result = NAN;
            const int status = bsp_rd_measure(meter_rx_buf[2], meter_rx_buf[3], diode, &result);
            if (status != 0)
                g_sample_task.cmd_status = status == -2 ? POWER_CMD_STATUS_FAILED : POWER_CMD_STATUS_TIMEOUT;
            meter_tx_buf[2] = g_sample_task.cmd_status;
            /* Keep the current API: ohms for resistance, volts for diode. */
            memcpy(&meter_tx_buf[3], &result, sizeof(result));
            task_com_resume();
            g_sample_task.cmd_type = NORMAL_LOOP_EVENT;
            break;
        }
        case SET_FREQUENCY:

            break;
        case GET_24PIN_VOLTAGE:
            M_SPI_DEBUG("GET_24PIN_VOLTAGE\r\n");
            pin_num = meter_rx_buf[2];
            pin_num = pin_num - 1; // The external pin_num is 1-based; convert to 0-based here
            bsp_select_24pin_channel(pin_num, 1);

            ads1256_ch_index = 2;
            d_trigger_ch_index = 2;
            latest_sample_ch_sel[ads1256_ch_index] = 8; // Set latest_sample_ch_sel to 8 first to indicate that data is not ready
            if (ads1256_ch_index == 0 && d_trigger_ch_index != 0xff)
                bsp_ads1256_ch0_select(d_trigger_ch_index);
            else if (ads1256_ch_index == 1 && d_trigger_ch_index != 0xff)
                bsp_ads1256_ch1_select(d_trigger_ch_index);
            else if (ads1256_ch_index == 2 && d_trigger_ch_index != 0xff)
                bsp_ads1256_ch2_select(d_trigger_ch_index);
            if (ads1256_ch_index < 3 && d_trigger_ch_index != 0xff)
            {
                t0 = HAL_GetTick();
                while (latest_sample_ch_sel[ads1256_ch_index] != d_trigger_ch_index)
                {
                    if ((HAL_GetTick() - t0) >= 2000U) // Wait at most 2 s
                    {
                        // Can be changed to a timeout status according to the project's status definitions
                        g_sample_task.cmd_status = POWER_CMD_STATUS_TIMEOUT;
                        M_SPI_INFO("SINGLE_VOL_GET timeout\r\n");
                        break;
                    }
                    osDelay(1);
                }
            }

            M_SPI_INFO("ads1256_ch_index: %d, d_trigger_ch_index: %d, latest_sample_ch_sel: %d\r\n", ads1256_ch_index, d_trigger_ch_index, latest_sample_ch_sel[ads1256_ch_index]);
            memcpy(&meter_tx_buf[3], (const void *)&latest_sample_data[ads1256_ch_index], sizeof(float));
            M_SPI_DEBUG("latest_sample_raw_data: %f\r\n", latest_sample_raw_data[ads1256_ch_index]);
            M_SPI_DEBUG("SINGLE_VOL_GET: channel %d, voltage %f\r\n", ads1256_ch_index, latest_sample_data[ads1256_ch_index]);

            bsp_select_24pin_channel(pin_num, 0);
            task_com_resume();
            g_sample_task.cmd_type = NORMAL_LOOP_EVENT;
            break;
        case SEL_PIN_24:
            pin_num = meter_rx_buf[2];
            bsp_select_24pin_channel(pin_num, 1);
            task_com_resume();
            g_sample_task.cmd_type = NORMAL_LOOP_EVENT;
            break;
        case SEL_PIN_PN:
            pin_p = meter_rx_buf[2];
            pin_n = meter_rx_buf[3];
            bsp_rd_select_pin(pin_p, pin_n, 1);
            M_SPI_DEBUG("SEL_PIN_PN: pin_p %d, pin_n %d\r\n", pin_p, pin_n);
            task_com_resume();
            g_sample_task.cmd_type = NORMAL_LOOP_EVENT;
            break;
        case SEL_LIM_GEAR:
            M_SPI_DEBUG("SEL_LIM_GEAR\r\n");
            uint8_t idx_lim_gear = meter_rx_buf[2];
            uint8_t lim_gear = meter_rx_buf[3];
            if (idx_lim_gear >= 8 || (lim_gear != GEAR_uA && lim_gear != GEAR_mA) ||
                (lim_gear == GEAR_uA && bsp_lim_is_enabled()))
            {
                meter_tx_buf[2] = POWER_CMD_STATUS_FAILED;
                task_com_resume();
                g_sample_task.cmd_type = NORMAL_LOOP_EVENT;
                break;
            }
            meter_tx_buf[2] = POWER_CMD_STATUS_SUCCESS;
            // Shared limiter is inhibited by any uA rail in bsp_lim_rst_set.
            uint8_t lim_gear_ua_count = 0;
            for (uint8_t i = 0; i < 8; i++)
                if (i != idx_lim_gear) // Other gears
                    if (!lim_gear_status[i]())
                        lim_gear_ua_count++; // Count the other gears whose current limit is in the uA gear

            if (idx_lim_gear == 0)
            {
                bsp_rly_gear_set(lim_gear, VCC_RLY);
                g_calibration_manager.data.da_data.vcc_ref_gain = 0.1;
                g_calibration_manager.data.da_data.vcc_ref_offset = 0;
            }
            else if (idx_lim_gear == 1)
            {
                bsp_rly_gear_set(lim_gear, IOVCC_RLY);
                g_calibration_manager.data.da_data.iovcc_ref_gain = 0.1;
                g_calibration_manager.data.da_data.iovcc_ref_offset = 0;
            }
            else if (idx_lim_gear == 2)
            {
                bsp_rly_gear_set(lim_gear, VSP_RLY);
                g_calibration_manager.data.da_data.vsp_ref_gain = 0.1;
                g_calibration_manager.data.da_data.vsp_ref_offset = 0;
            }
            else if (idx_lim_gear == 3)
            {
                bsp_rly_gear_set(lim_gear, VSN_RLY);
                g_calibration_manager.data.da_data.vsn_ref_gain = 0.1;
                g_calibration_manager.data.da_data.vsn_ref_offset = 0;
            }
            else if (idx_lim_gear == 4)
            {
                bsp_rly_gear_set(lim_gear, AVDD_RLY);
                g_calibration_manager.data.da_data.avdd_ref_gain = 0.1;
                g_calibration_manager.data.da_data.avdd_ref_offset = 0;
            }
            else if (idx_lim_gear == 5)
            {
                bsp_rly_gear_set(lim_gear, VDD_RLY);
                g_calibration_manager.data.da_data.vdd_ref_gain = 0.1;
                g_calibration_manager.data.da_data.vdd_ref_offset = 0;
            }
            else if (idx_lim_gear == 6)
            {
                bsp_rly_gear_set(lim_gear, ELVDD_RLY);
                g_calibration_manager.data.da_data.elvdd_ref_gain = 0.1;
                g_calibration_manager.data.da_data.elvdd_ref_offset = 0;
            }
            else if (idx_lim_gear == 7)
            {
                bsp_rly_gear_set(lim_gear, ELVSS_RLY);
                g_calibration_manager.data.da_data.elvss_ref_gain = 0.1;
                g_calibration_manager.data.da_data.elvss_ref_offset = 0;
            }
            M_SPI_DEBUG("idx_lim_gear: %d, lim_gear: %d\r\n", idx_lim_gear, lim_gear);
            M_SPI_DEBUG("lim_gear_ua_count: %d\r\n", lim_gear_ua_count);
            task_com_resume();
            g_sample_task.cmd_type = NORMAL_LOOP_EVENT;
            break;
        case ZERO_CURRENT:
        {
            extern void current_zero_commit(const float measured_ma[8]);
            float measured[8] = {0};
            bool valid = true;
            const uint32_t zero_start = HAL_GetTick();
            for (uint8_t rail = 0; rail < 8 && valid; ++rail)
            {
                /* One settled result per rail; retain the readiness checks. */
                if (HAL_GetTick() - zero_start > 7000U || !meter_wait_v_c_ready(rail, 1)) { valid = false; break; }
                sample_data_cali();
                float value = latest_sample_data[ads1256_ch_index];
                if (!isfinite(value)) { valid = false; break; }
                measured[rail] = value;
            }
            if (valid)
            {
                current_zero_commit(measured);
                meter_tx_buf[2] = POWER_CMD_STATUS_SUCCESS;
                meter_tx_buf[3] = 0x5A;
            }
            else meter_tx_buf[2] = POWER_CMD_STATUS_FAILED;
            task_com_resume();
            g_sample_task.cmd_type = NORMAL_LOOP_EVENT;
            break;
        }
        case BACKLIGHT_ON:
            if ((meter_rx_buf[2] != 1 && meter_rx_buf[2] != 2) || meter_rx_buf[3] > 1)
                meter_tx_buf[2] = POWER_CMD_STATUS_FAILED;
            else
            {
                bsp_backlight_set(meter_rx_buf[2], meter_rx_buf[3] ? 10 : 0);
                meter_tx_buf[2] = POWER_CMD_STATUS_SUCCESS;
                meter_tx_buf[3] = 0x42;
                meter_tx_buf[4] = meter_rx_buf[2];
                meter_tx_buf[5] = meter_rx_buf[3];
            }
            task_com_resume();
            g_sample_task.cmd_type = NORMAL_LOOP_EVENT;
            break;
        case READ_DA_DATA:
            usr_idx = meter_rx_buf[2];
            if (usr_idx >= 20U) /* power_order has 20 entries */
            {
                M_SPI_DEBUG("READ_DA_DATA: invalid index %d\r\n", usr_idx);
                meter_tx_buf[2] = POWER_CMD_STATUS_FAILED;
                task_com_resume();
                g_sample_task.cmd_type = NORMAL_LOOP_EVENT;
                break;
            }
            uint8_t dac_channel_index = power_order[usr_idx];
            dac_config_table_t *cfg = &dac_config_table[dac_channel_index];
            float da_data = (float)dac_chips[cfg->chip].val[cfg->channel];
            memcpy(&meter_tx_buf[3], &da_data, sizeof(float));
            M_SPI_DEBUG("READ_DA_DATA : %f\r\n", da_data);
            task_com_resume();
            g_sample_task.cmd_type = NORMAL_LOOP_EVENT;
            break;
        case READ_AD_DATA:
            usr_idx = meter_rx_buf[2];
            uint8_t data_type = meter_rx_buf[3];
            uint8_t gear = meter_rx_buf[4];
            M_SPI_DEBUG("usr_idx: %d\r\n", usr_idx);
            /* sample_vol_map has 15 rows (type 0), sample_cur_map 11 rows (type 1) */
            if ((data_type > 1U) || (data_type == 0U && usr_idx >= 15U) ||
                (data_type == 1U && usr_idx >= 11U))
            {
                M_SPI_DEBUG("READ_AD_DATA: invalid index %d/%d\r\n", usr_idx, data_type);
                meter_tx_buf[2] = POWER_CMD_STATUS_FAILED;
                task_com_resume();
                g_sample_task.cmd_type = NORMAL_LOOP_EVENT;
                break;
            }
            if (usr_idx < 8U)
            {
                if (!power_enable_status[usr_idx]())
                {
                    M_SPI_DEBUG("usr_idx:%d not enable,break\r\n", usr_idx);
                    memset(&meter_tx_buf[3], 0, sizeof(float));
                    meter_tx_buf[2] = POWER_CMD_STATUS_SUCCESS;
                    task_com_resume();
                    g_sample_task.cmd_type = NORMAL_LOOP_EVENT;
                    break;
                }
            }
            if (!meter_wait_v_c_ready(usr_idx, data_type))
            {
                bsp_close_24pin_channel();
                bsp_close_40pin_channel();
                meter_tx_buf[2] = POWER_CMD_STATUS_TIMEOUT;
                task_com_resume();
                g_sample_task.cmd_type = NORMAL_LOOP_EVENT;
                break;
            }
            // After measuring the 24-pin and 40-pin paths, close their channels to avoid interference
            if (data_type == 0 && usr_idx == 10)
                bsp_close_24pin_channel();
            if (data_type == 0 && usr_idx == 9)
                bsp_close_40pin_channel();

            M_SPI_DEBUG("ads1256_ch_index: %d, d_trigger_ch_index: %d, latest_sample_ch_sel: %d\r\n", ads1256_ch_index, d_trigger_ch_index, latest_sample_ch_sel[ads1256_ch_index]);
            memcpy(&meter_tx_buf[3], (const void *)&latest_sample_raw_data[ads1256_ch_index], sizeof(float));
            meter_tx_buf[2] = POWER_CMD_STATUS_SUCCESS;
            M_SPI_DEBUG("latest_sample_raw_data: %f\r\n", latest_sample_raw_data[ads1256_ch_index]);
            task_com_resume();
            g_sample_task.cmd_type = NORMAL_LOOP_EVENT;
            break;
        case self_test:
            cali_zero();
            task_com_resume();
            g_sample_task.cmd_type = NORMAL_LOOP_EVENT;
            break;
        case CMD_ENTER_BOOT:
        {
            M_SPI_DEBUG("ENTER BOOTLOADER REQUEST\r\n");
            meter_tx_buf[2] = g_sample_task.cmd_status; /* ACK */
            task_com_resume();                          /* Send the ACK frame to the host */
            g_sample_task.cmd_type = NORMAL_LOOP_EVENT;
            break;
        }
        case WRITE_CALI_CHANNEL:
        {
            const uint8_t group = meter_rx_buf[2], rail = meter_rx_buf[3];
            float values[8];
            memcpy(values, &meter_rx_buf[4], sizeof(values));
            meter_tx_buf[2] = calibration_channel_save(group, rail, values) == HAL_OK ? POWER_CMD_STATUS_SUCCESS : POWER_CMD_STATUS_FAILED;
            meter_tx_buf[3] = 0x53; meter_tx_buf[4] = group; meter_tx_buf[5] = rail;
            task_com_resume();
            g_sample_task.cmd_type = NORMAL_LOOP_EVENT;
            break;
        }
        case WRITE_CALI_GROUP:
        case WRITE_CALI_DATA:
        {
            M_SPI_DEBUG("WRITE_CALI_DATA\r\n");
            calibration_data_t *cal = &g_calibration_manager.data;

            // Temporary buffer for assembling the 80 floats
            static float temp_cali_data[80] = {0};
            static uint8_t next_cali_packet = 0;
            static uint8_t active_cali_group = 0;
            static uint32_t last_cali_packet_tick = 0;
            static calibration_data_t previous_calibration;
            float da_cali_data[16] = {0};
            float ad_v_cali_data[16] = {0};
            float ad_c_ma_cali_data[16] = {0};
            float ad_c_ua_cali_data[16] = {0};
            /* Legacy names: these are the FIRST/SECOND four rails' uA HIGH-
             * voltage coefficients, not independent voltage/current sources. */
            float ad_v_i_cali_data[8] = {0};
            float ad_c_i_cali_data[8] = {0};

            // 1. Read the current packet sequence number (0~7)
            const bool partial = g_sample_task.cmd_type == WRITE_CALI_GROUP;
            const uint8_t group = partial ? meter_rx_buf[2] : 0;
            uint8_t num = meter_rx_buf[partial ? 3 : 2];
            uint8_t *ptr = &meter_rx_buf[partial ? 4 : 3];
            const uint8_t total = group == 0 ? 80 : group == 5 ? 64 : group == 4 ? 40 : group == 2 ? 16 : 32;
            const uint8_t base = group == 2 ? 32 : group == 3 ? 48 : 0;
            const uint8_t packet_count = (total + 9U) / 10U;

            // Guard against num being out of range (valid values are 0~7)
            const uint32_t packet_tick = HAL_GetTick();
            if (num == 0)
            {
                next_cali_packet = 0;
                active_cali_group = group;
                memset(temp_cali_data, 0, sizeof(temp_cali_data));
            }
            if ((partial && (group < 1 || group > 5)) ||
                num >= packet_count || group != active_cali_group || num != next_cali_packet ||
                (num != 0 && (uint32_t)(packet_tick - last_cali_packet_tick) > 5000U))
            {
                M_SPI_DEBUG("Invalid num: %d\r\n", num);
                next_cali_packet = 0;
                meter_tx_buf[2] = POWER_CMD_STATUS_FAILED;
                task_com_resume();
                g_sample_task.cmd_type = NORMAL_LOOP_EVENT;
                break;
            }

            // 2. Copy the current packet's 10 floats (40 bytes) into the corresponding positions of the temporary buffer
            const uint8_t remaining = total - num * 10U;
            const uint8_t item_count = remaining < 10U ? remaining : 10U;
            memcpy(&temp_cali_data[base + num * 10], ptr, item_count * sizeof(float));
            bool packet_valid = true;
            for (uint8_t j = 0; j < item_count; ++j)
            {
                const float value = temp_cali_data[base + num * 10 + j];
                /* Every even item is a gain. Avoid NaN/Inf, zero gain and overflow
                 * in voltage gain * 1000 and current output * 1000. */
                if (!isfinite(value) || fabsf(value) > 1.0e12f ||
                    (group == 5 ? ((((num*10U+j)%8U) == 0U || ((num*10U+j)%8U) == 2U || ((num*10U+j)%8U) == 4U) && value <= 1e-12f) :
                     group == 4 ? ((j % 5U == 0U || j % 5U == 2U) && value <= 1e-12f) :
                     ((j % 2U) == 0U && fabsf(value) < 1.0e-12f)))
                    packet_valid = false;
            }
            if (!packet_valid)
            {
                next_cali_packet = 0;
                meter_tx_buf[2] = POWER_CMD_STATUS_FAILED;
                task_com_resume();
                g_sample_task.cmd_type = NORMAL_LOOP_EVENT;
                break;
            }
            next_cali_packet = num + 1U;
            last_cali_packet_tick = packet_tick;
            if (partial)
            {
                /* Explicit ACK signature: old firmware's unknown-command reply
                 * must never be mistaken for a successful grouped write. */
                meter_tx_buf[3] = 0x43;
                meter_tx_buf[4] = group;
                meter_tx_buf[5] = num;
            }

            // 3. Distribute the data only after the last packet (num == 7) is received
            if (num == packet_count - 1U)
            {
                next_cali_packet = 0;
                previous_calibration = *cal;
                if (group == 4 || group == 5)
                {
                    if ((group == 5 ? calibration_ma3_save(temp_cali_data) : calibration_ma2_save(temp_cali_data)) != HAL_OK)
                    {
                        *cal = previous_calibration;
                        meter_tx_buf[2] = POWER_CMD_STATUS_FAILED;
                    }
                    else
                    {
                        meter_tx_buf[2] = POWER_CMD_STATUS_SUCCESS;
                        print_all_calibration_data();
                    }
                    task_com_resume();
                    g_sample_task.cmd_type = NORMAL_LOOP_EVENT;
                    break;
                }
                /* An explicit legacy mA/full write switches back to one segment. */
                if (group == 0 || group == 2) cal->reserved[0] = 0;
                uint8_t *p_src = (uint8_t *)temp_cali_data;

                // Copy the first 16 floats (indices 0~15) into da_cali_data
                memcpy(da_cali_data, p_src, sizeof(da_cali_data));
                p_src += sizeof(da_cali_data);

                // Copy 16 floats (indices 16~31) into ad_v_cali_data
                memcpy(ad_v_cali_data, p_src, sizeof(ad_v_cali_data));
                p_src += sizeof(ad_v_cali_data);

                // Copy 16 floats (indices 32~47) into ad_c_ma_cali_data
                memcpy(ad_c_ma_cali_data, p_src, sizeof(ad_c_ma_cali_data));
                p_src += sizeof(ad_c_ma_cali_data);

                // Copy 16 floats (indices 48~63) into ad_c_ua_cali_data
                memcpy(ad_c_ua_cali_data, p_src, sizeof(ad_c_ua_cali_data));
                p_src += sizeof(ad_c_ua_cali_data);

                // Copy 8 floats (indices 64~71) into ad_v_i_cali_data
                memcpy(ad_v_i_cali_data, p_src, sizeof(ad_v_i_cali_data));
                p_src += sizeof(ad_v_i_cali_data);

                // Copy 8 floats (indices 72~79) into ad_c_i_cali_data
                memcpy(ad_c_i_cali_data, p_src, sizeof(ad_c_i_cali_data));
                p_src += sizeof(ad_c_i_cali_data);

                M_SPI_DEBUG("All 80 calibration data received!\r\n");
                // ================= Start writing calibration values =================

                // 5. Write the DA calibration values
                // Order: vcc_set_gain, vcc_set_offset, iovcc, vsp, vsn, avdd, vdd, elvdd, elvss
                if (group == 0 || group == 1)
                {
                cal->da_data.vcc_set_gain = da_cali_data[0];
                cal->da_data.vcc_set_offset = da_cali_data[1];

                cal->da_data.iovcc_set_gain = da_cali_data[2];
                cal->da_data.iovcc_set_offset = da_cali_data[3];

                cal->da_data.vsp_set_gain = da_cali_data[4];
                cal->da_data.vsp_set_offset = da_cali_data[5];

                cal->da_data.vsn_set_gain = da_cali_data[6];
                cal->da_data.vsn_set_offset = da_cali_data[7];

                cal->da_data.avdd_set_gain = da_cali_data[8];
                cal->da_data.avdd_set_offset = da_cali_data[9];

                cal->da_data.vdd_set_gain = da_cali_data[10];
                cal->da_data.vdd_set_offset = da_cali_data[11];

                cal->da_data.elvdd_set_gain = da_cali_data[12];
                cal->da_data.elvdd_set_offset = da_cali_data[13];

                cal->da_data.elvss_set_gain = da_cali_data[14];
                cal->da_data.elvss_set_offset = da_cali_data[15];
                // 6. Write the AD voltage calibration values
                uint8_t v_idx_map[8] = {0, 1, 7, 3, 5, 6, 4, 2}; // Host data indices corresponding to physical channels 0~7
                for (uint8_t i = 0; i < 8; i++)
                {

                    uint8_t idx = v_idx_map[i];
                    cal->ad_data.ch0_gain[i] = ad_v_cali_data[idx * 2] * 1000; // Even indices are gain
                    cal->ad_data.ch0_offset[i] = ad_v_cali_data[idx * 2 + 1];  // Odd indices are offset
                }

                }
                // 7. Write the AD current calibration values (ADCI gain and offset)
                if (group == 0 || group == 2)
                {
                cal->ad_data.ch3_gain = ad_c_ma_cali_data[0];
                cal->ad_data.ch3_offset = ad_c_ma_cali_data[1];
                cal->ad_data.ch4_gain = ad_c_ma_cali_data[2];
                cal->ad_data.ch4_offset = ad_c_ma_cali_data[3];
                cal->ad_data.ch5_gain = ad_c_ma_cali_data[4];
                cal->ad_data.ch5_offset = ad_c_ma_cali_data[5];
                /* Host fits positive current magnitude in A against raw ADC V.
                 * sample_data_cali converts A to mA after applying these pairs. */
                cal->ad_data.ch6_gain = ad_c_ma_cali_data[6];
                cal->ad_data.ch6_offset = ad_c_ma_cali_data[7];

                cal->ad_data.ch1_gain[7] = ad_c_ma_cali_data[8];
                cal->ad_data.ch1_offset[7] = ad_c_ma_cali_data[9];
                cal->ad_data.ch7_gain = ad_c_ma_cali_data[10];
                cal->ad_data.ch7_offset = ad_c_ma_cali_data[11];
                cal->ad_data.ch1_gain[2] = ad_c_ma_cali_data[12];
                cal->ad_data.ch1_offset[2] = ad_c_ma_cali_data[13];
                cal->ad_data.ch1_gain[3] = ad_c_ma_cali_data[14];
                cal->ad_data.ch1_offset[3] = ad_c_ma_cali_data[15];

                }
                if (group == 0 || group == 3)
                {
                cal->ad_data.ch3_gain_ua = ad_c_ua_cali_data[0];
                cal->ad_data.ch3_offset_ua = ad_c_ua_cali_data[1];
                cal->ad_data.ch4_gain_ua = ad_c_ua_cali_data[2];
                cal->ad_data.ch4_offset_ua = ad_c_ua_cali_data[3];
                cal->ad_data.ch5_gain_ua = ad_c_ua_cali_data[4];
                cal->ad_data.ch5_offset_ua = ad_c_ua_cali_data[5];
                cal->ad_data.ch6_gain_ua = ad_c_ua_cali_data[6];
                cal->ad_data.ch6_offset_ua = ad_c_ua_cali_data[7];

                cal->ad_data.ch1_gain_ua[7] = ad_c_ua_cali_data[8];
                cal->ad_data.ch1_offset_ua[7] = ad_c_ua_cali_data[9];
                cal->ad_data.ch7_gain_ua = ad_c_ua_cali_data[10];
                cal->ad_data.ch7_offset_ua = ad_c_ua_cali_data[11];
                cal->ad_data.ch1_gain_ua[2] = ad_c_ua_cali_data[12];
                cal->ad_data.ch1_offset_ua[2] = ad_c_ua_cali_data[13];
                cal->ad_data.ch1_gain_ua[3] = ad_c_ua_cali_data[14];
                cal->ad_data.ch1_offset_ua[3] = ad_c_ua_cali_data[15];

                cal->ad_data.ch3_gain_ua1 = ad_v_i_cali_data[0];
                cal->ad_data.ch3_offset_ua1 = ad_v_i_cali_data[1];
                cal->ad_data.ch4_gain_ua1 = ad_v_i_cali_data[2];
                cal->ad_data.ch4_offset_ua1 = ad_v_i_cali_data[3];
                cal->ad_data.ch5_gain_ua1 = ad_v_i_cali_data[4];
                cal->ad_data.ch5_offset_ua1 = ad_v_i_cali_data[5];
                cal->ad_data.ch6_gain_ua1 = ad_v_i_cali_data[6];
                cal->ad_data.ch6_offset_ua1 = ad_v_i_cali_data[7];
                cal->ad_data.ch1_gain_ua1[7] = ad_c_i_cali_data[0];
                cal->ad_data.ch1_offset_ua1[7] = ad_c_i_cali_data[1];
                cal->ad_data.ch7_gain_ua1 = ad_c_i_cali_data[2];
                cal->ad_data.ch7_offset_ua1 = ad_c_i_cali_data[3];
                cal->ad_data.ch1_gain_ua1[2] = ad_c_i_cali_data[4];
                cal->ad_data.ch1_offset_ua1[2] = ad_c_i_cali_data[5];
                cal->ad_data.ch1_gain_ua1[3] = ad_c_i_cali_data[6];
                cal->ad_data.ch1_offset_ua1[3] = ad_c_i_cali_data[7];

                }
                M_SPI_DEBUG("Calibration data applied successfully!\r\n");

                // ================= Print the final calibration values after assignment =================
                const char *pwr_names[8] = {"VCC", "IOVCC", "VSP", "VSN", "AVDD", "VDD", "ELVDD", "ELVSS"};
                const char *cur_names[8] = {"CH3", "CH4", "CH5", "CH6", "CH1[7]", "CH7", "CH1[2]", "CH1[3]"};
                M_SPI_DEBUG("\r\n========== 1. Final DA set-voltage calibration values ==========\r\n");
                M_SPI_DEBUG("%s: gain=%.6f, offset=%.6f\r\n", pwr_names[0], cal->da_data.vcc_set_gain, cal->da_data.vcc_set_offset);
                M_SPI_DEBUG("%s: gain=%.6f, offset=%.6f\r\n", pwr_names[1], cal->da_data.iovcc_set_gain, cal->da_data.iovcc_set_offset);
                M_SPI_DEBUG("%s: gain=%.6f, offset=%.6f\r\n", pwr_names[2], cal->da_data.vsp_set_gain, cal->da_data.vsp_set_offset);
                M_SPI_DEBUG("%s: gain=%.6f, offset=%.6f\r\n", pwr_names[3], cal->da_data.vsn_set_gain, cal->da_data.vsn_set_offset);
                M_SPI_DEBUG("%s: gain=%.6f, offset=%.6f\r\n", pwr_names[4], cal->da_data.avdd_set_gain, cal->da_data.avdd_set_offset);
                M_SPI_DEBUG("%s: gain=%.6f, offset=%.6f\r\n", pwr_names[5], cal->da_data.vdd_set_gain, cal->da_data.vdd_set_offset);
                M_SPI_DEBUG("%s: gain=%.6f, offset=%.6f\r\n", pwr_names[6], cal->da_data.elvdd_set_gain, cal->da_data.elvdd_set_offset);
                M_SPI_DEBUG("%s: gain=%.6f, offset=%.6f\r\n", pwr_names[7], cal->da_data.elvss_set_gain, cal->da_data.elvss_set_offset);
                M_SPI_DEBUG("\r\n========== 2. Final AD voltage calibration values (physical channels 0~7) ==========\r\n");
                for (uint8_t i = 0; i < 8; i++)
                {
                    M_SPI_DEBUG("PHY_CH%d: gain=%.6f, offset=%.6f\r\n", i, cal->ad_data.ch0_gain[i], cal->ad_data.ch0_offset[i]);
                }
                M_SPI_DEBUG("\r\n========== 3. Final AD mA current calibration values ==========\r\n");
                M_SPI_DEBUG("%s: gain=%.6f, offset=%.6f\r\n", cur_names[0], cal->ad_data.ch3_gain, cal->ad_data.ch3_offset);
                M_SPI_DEBUG("%s: gain=%.6f, offset=%.6f\r\n", cur_names[1], cal->ad_data.ch4_gain, cal->ad_data.ch4_offset);
                M_SPI_DEBUG("%s: gain=%.6f, offset=%.6f\r\n", cur_names[2], cal->ad_data.ch5_gain, cal->ad_data.ch5_offset);
                M_SPI_DEBUG("%s: gain=%.6f, offset=%.6f\r\n", cur_names[3], cal->ad_data.ch6_gain, cal->ad_data.ch6_offset); // Already negated
                M_SPI_DEBUG("%s: gain=%.6f, offset=%.6f\r\n", cur_names[4], cal->ad_data.ch1_gain[7], cal->ad_data.ch1_offset[7]);
                M_SPI_DEBUG("%s: gain=%.6f, offset=%.6f\r\n", cur_names[5], cal->ad_data.ch7_gain, cal->ad_data.ch7_offset);
                M_SPI_DEBUG("%s: gain=%.6f, offset=%.6f\r\n", cur_names[6], cal->ad_data.ch1_gain[2], cal->ad_data.ch1_offset[2]);
                M_SPI_DEBUG("%s: gain=%.6f, offset=%.6f\r\n", cur_names[7], cal->ad_data.ch1_gain[3], cal->ad_data.ch1_offset[3]); // Already negated
                M_SPI_DEBUG("\r\n========== 4. Final AD uA current calibration values ==========\r\n");
                M_SPI_DEBUG("%s: gain=%.6f, offset=%.6f\r\n", cur_names[0], cal->ad_data.ch3_gain_ua, cal->ad_data.ch3_offset_ua);
                M_SPI_DEBUG("%s: gain=%.6f, offset=%.6f\r\n", cur_names[1], cal->ad_data.ch4_gain_ua, cal->ad_data.ch4_offset_ua);
                M_SPI_DEBUG("%s: gain=%.6f, offset=%.6f\r\n", cur_names[2], cal->ad_data.ch5_gain_ua, cal->ad_data.ch5_offset_ua);
                M_SPI_DEBUG("%s: gain=%.6f, offset=%.6f\r\n", cur_names[3], cal->ad_data.ch6_gain_ua, cal->ad_data.ch6_offset_ua); // Already negated
                M_SPI_DEBUG("%s: gain=%.6f, offset=%.6f\r\n", cur_names[4], cal->ad_data.ch1_gain_ua[7], cal->ad_data.ch1_offset_ua[7]);
                M_SPI_DEBUG("%s: gain=%.6f, offset=%.6f\r\n", cur_names[5], cal->ad_data.ch7_gain_ua, cal->ad_data.ch7_offset_ua);
                M_SPI_DEBUG("%s: gain=%.6f, offset=%.6f\r\n", cur_names[6], cal->ad_data.ch1_gain_ua[2], cal->ad_data.ch1_offset_ua[2]);
                M_SPI_DEBUG("%s: gain=%.6f, offset=%.6f\r\n", cur_names[7], cal->ad_data.ch1_gain_ua[3], cal->ad_data.ch1_offset_ua[3]); // Already negated

                M_SPI_DEBUG("%s: gain=%.6f, offset=%.6f\r\n", cur_names[0], cal->ad_data.ch3_gain_ua1, cal->ad_data.ch3_offset_ua1);
                M_SPI_DEBUG("%s: gain=%.6f, offset=%.6f\r\n", cur_names[1], cal->ad_data.ch4_gain_ua1, cal->ad_data.ch4_offset_ua1);
                M_SPI_DEBUG("%s: gain=%.6f, offset=%.6f\r\n", cur_names[2], cal->ad_data.ch5_gain_ua1, cal->ad_data.ch5_offset_ua1);
                M_SPI_DEBUG("%s: gain=%.6f, offset=%.6f\r\n", cur_names[3], cal->ad_data.ch6_gain_ua1, cal->ad_data.ch6_offset_ua1); // Already negated
                M_SPI_DEBUG("%s: gain=%.6f, offset=%.6f\r\n", cur_names[4], cal->ad_data.ch1_gain_ua1[7], cal->ad_data.ch1_offset_ua1[7]);
                M_SPI_DEBUG("%s: gain=%.6f, offset=%.6f\r\n", cur_names[5], cal->ad_data.ch7_gain_ua1, cal->ad_data.ch7_offset_ua1);
                M_SPI_DEBUG("%s: gain=%.6f, offset=%.6f\r\n", cur_names[6], cal->ad_data.ch1_gain_ua1[2], cal->ad_data.ch1_offset_ua1[2]);
                M_SPI_DEBUG("%s: gain=%.6f, offset=%.6f\r\n", cur_names[7], cal->ad_data.ch1_gain_ua1[3], cal->ad_data.ch1_offset_ua1[3]); // Already negated

                M_SPI_DEBUG("Calibration data applied successfully!\r\n");
                if (calibration_save() != HAL_OK)
                {
                    /* Do not leave failed candidate coefficients active in RAM. */
                    *cal = previous_calibration;
                    meter_tx_buf[2] = POWER_CMD_STATUS_FAILED;
                }
            }
            task_com_resume();
            g_sample_task.cmd_type = NORMAL_LOOP_EVENT;
            break;
        }
        default:
            M_SPI_DEBUG("unknow command\r\n");
            task_com_resume();
            g_sample_task.cmd_type = NORMAL_LOOP_EVENT;
            break;
        }

        osDelay(5);
    }
}

bool meter_wait_v_c_ready(uint8_t sample_id, uint8_t type)
{
#if defined(ADC_TEST_AVDD_ONLY)
    if (type != 1U || sample_id != 4U) {
        g_sample_task.cmd_status = POWER_CMD_STATUS_TIMEOUT;
        return false;
    }
#endif
    if (type == 0) // Voltage
    {
        ads1256_ch_index = sample_vol_map[sample_id][0];
        d_trigger_ch_index = sample_vol_map[sample_id][1];
    }
    else if (type == 1) // Current
    {
        ads1256_ch_index = sample_cur_map[sample_id][0];
        d_trigger_ch_index = sample_cur_map[sample_id][1];
    }
    const uint32_t required_updates =
        (ads1256_ch_index < 3U && d_trigger_ch_index != 0xffU) ? 2U : 1U;

    HAL_NVIC_DisableIRQ(EXTI2_IRQn); // Temporarily mask the sampling interrupt while switching the sampling channel
    /* Keep voltage and current reads on the requested input until settled. */
    const uint8_t saved_channels = dev_vol.channel_en;
    if (saved_channels != 0U)
        dev_vol.channel_en = (uint8_t)(1U << ads1256_ch_index);
    if (ads1256_ch_index == 0 && d_trigger_ch_index != 0xff)
        bsp_ads1256_ch0_select(d_trigger_ch_index);
    else if (ads1256_ch_index == 1 && d_trigger_ch_index != 0xff)
        bsp_ads1256_ch1_select(d_trigger_ch_index);
    else if (ads1256_ch_index == 2 && d_trigger_ch_index != 0xff)
        bsp_ads1256_ch2_select(d_trigger_ch_index);
    uint32_t start_seq = sample_update_seq[ads1256_ch_index];
    HAL_NVIC_EnableIRQ(EXTI2_IRQn);

    if (type == 1U)
    {
        /* Allow the selected current input to settle, then require fresh
         * published samples rather than accepting data from this delay. */
        const uint32_t settle_start = HAL_GetTick();
        while ((uint32_t)(HAL_GetTick() - settle_start) < 100U)
        {
            process_adc_sample_notification(1U);
            osDelay(1);
        }
        start_seq = sample_update_seq[ads1256_ch_index];
    }

    const uint32_t t0 = HAL_GetTick();
    bool ready = true;
    /* Leave time for PGA calibration and overload recovery. */
    const uint32_t sample_timeout_ms = type == 1U ? 8000U : 2000U;
    while ((uint32_t)(sample_update_seq[ads1256_ch_index] - start_seq) < required_updates ||
           (d_trigger_ch_index != 0xffU && latest_sample_ch_sel[ads1256_ch_index] != d_trigger_ch_index))
    {
        if ((HAL_GetTick() - t0) >= sample_timeout_ms)
        {
            g_sample_task.cmd_status = POWER_CMD_STATUS_TIMEOUT;
            M_SPI_INFO("ADC timeout: ch=%u mux=%u updates=%lu/%lu\r\n",
                       (unsigned)ads1256_ch_index, (unsigned)d_trigger_ch_index,
                       (unsigned long)(sample_update_seq[ads1256_ch_index] - start_seq),
                        (unsigned long)required_updates);
            const uint8_t path = dev_vol.path;
            M_SPI_INFO("ADC state: fault=%u work_ch=%u path=%u PGA=%u cal=%u retry=%u readback_failures=%u near_full=%u low_count=%u\r\n",
                       (unsigned)dev_vol.fault, (unsigned)dev_vol.work_channel,
                       (unsigned)path, (unsigned)(1U << dev_vol.applied_gain),
                       (unsigned)dev_vol.calibrating, (unsigned)dev_vol.retry_config,
                       (unsigned)dev_vol.config_failures,
                       path < 11U ? (unsigned)dev_vol.ranges[path].near_full : 0U,
                       path < 11U ? (unsigned)dev_vol.ranges[path].low_count : 0U);
            ready = false;
            break;
        }
        process_adc_sample_notification(1U);
    }
    HAL_NVIC_DisableIRQ(EXTI2_IRQn);
    dev_vol.channel_en = saved_channels;
    HAL_NVIC_EnableIRQ(EXTI2_IRQn);
    if (ready) process_adc_sample_notification(0U);
    return ready;
}
void task_sample_suspend(void)
{
    osThreadSuspend(task_sample_handle);
}

void task_sample_resume(void)
{
    osThreadResume(task_sample_handle);
}

void task_sample_task_mutex_acquire(void)
{
    osMutexAcquire(sample_mutex, osWaitForever);
}

osStatus_t task_sample_task_mutex_try_acquire(void)
{
    /* Non-blocking variant: NORMAL_LOOP_EVENT must not queue on this mutex.
       com_handle_spi suspends itself WHILE holding the mutex (waiting for the
       command case to fill the response); if the display loop queued on the
       mutex at that moment it would never wake and the com task would stay
       suspended forever (M_INT stuck low, all host commands time out). */
    return osMutexAcquire(sample_mutex, 0);
}

void task_sample_task_mutex_release(void)
{
    osMutexRelease(sample_mutex);
}

void task_sample_panel_event_post(panel_event_type_t event_type)
{
    if (event_type == PANEL_EVENT_NONE)
        return;

    taskENTER_CRITICAL();
    if (!panel_event_state.pending)
    {
        panel_event_state.sequence++;
        if (panel_event_state.sequence == 0U)
            panel_event_state.sequence = 1U;
        panel_event_state.type = (uint8_t)event_type;
        panel_event_state.pending = 1U;
    }
    taskEXIT_CRITICAL();
}
void task_sample_init(void)
{
#if defined(ADC_TEST_AVDD_ONLY)
    M_SPI_INFO("ADC TEST: AVDD current only, CH1/MUX7 locked, 10 SPS x1 single sample\r\n");
#endif
    M_SPI_INFO("ADC: fixed 10 SPS, PGA x1, single sample, finish display acquisition before commands\r\n");
    sample_mutex = osMutexNew(&sample_mutex_attributes);
    configASSERT(sample_mutex != NULL);

    task_sample_handle = osThreadNew(task_sample_run, NULL, &task_sample_attributes);
    configASSERT(task_sample_handle != NULL);
}

/* ==================== 8. Static private function implementations ==================== */

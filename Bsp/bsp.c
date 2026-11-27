#include <stdio.h>
#include <string.h>
#include "main.h"
#include "usart.h"
#include "usb_device.h"
#include "oled.h"
#include "i2c.h"

#include "crc.h"
#include "tim.h"
#include "bsp_lcd.h"
#include "dac.h"
/* drivers */
#include "retarget.h"
#include "delay.h"
#include "drv_ra_device.h"
/*usb driver*/
#include "usb_otg.h"
/*utils*/
#include "utils.h"
/*bsp*/
#include "bsp_mcp4728_ctl.h"
#include "bsp_i2c_bus.h"
#include "bsp.h"
#include "bsp_ads1256.h"
#include "bsp_channel_sel.h"
#include "bsp_dwt.h"
#include "bsp_mcp4728.h"
#include "bsp_spi_flash.h"
#include "bsp_calibration.h"
#include "bsp_power.h"
#include "task_sample.h"
#include "calibration_utils.h"
/* Private function prototypes */
static void bsp_print_version_info(void);
static HAL_StatusTypeDef bsp_init_adc_system(void);
static void bsp_test_spi_flash(void);
void test_pwm(void);
void test_ccp(void);

extern SPI_HandleTypeDef hspi2;
uint8_t id = 0x01;

/**
 * @brief Software version [Major.Minor.Patch.Build]. Part of the 16-byte boot
 *        metadata block; layout must match bootloader boot_version.h.
 */
__attribute__((section(".fw_version"), used)) uint8_t sw_version[4] = {0, 0, 0, 1};

/**
 * @brief Hardware version [Major.Minor.Patch.Build]
 */
__attribute__((section(".hw_version"), used)) uint8_t hw_version[4] = {0, 0, 0, 1};

/**
 * @brief Firmware CRC-32 over the app data area. Filled by the host before
 *        flashing and verified by the bootloader at boot.
 */
__attribute__((section(".boot_crc"), used)) uint8_t boot_crc[4] = {0, 0, 0, 0};

/**
 * @brief Reserved metadata bytes (kept zero).
 */
__attribute__((section(".boot_reserved"), used)) uint8_t boot_reserved[4] = {0, 0, 0, 0};

/**
 * @brief Magic number for firmware verification
 */
uint8_t magic_number[4] = {0x12, 0x34, 0xf8, 0x8f};

void bsp_init()
{
    bsp_retarget_init(&huart3);
    bsp_print_version_info();

    bsp_init_dwt();
    bsp_lcd_reset(&lcd);
    // TIME_DEBUG("test100: %lu ms\r\n", dwt_get_ms());
    // TIME_DEBUG("test100: %lu ms\r\n", dwt_get_ms());
    bsp_all_d_trigger_init();
    printf("------------------------------------------------------------------------------------05\r\n");
    printf("\r\n==================================================\r\n");
    printf(" all rly set ma.\r\n");
    printf("==================================================\r\n\r\n");
    bsp_delay_ms(2000);
    bsp_rly_gear_set_all(GEAR_mA);
    // 此处需延时2s, 等模块加载好后, 再进行继电器吸合, 否则突然增大电流会导致鲁班猫pmic进保护 bsp_rly_gear_set_all(GEAR_mA);
    printf("\r\n==================================================\r\n");
    printf(" calibration loading...\r\n");
    printf("==================================================\r\n\r\n");
    calibration_load();
    calibration_ma2_load();
    power_set_defaults();
    calibration_save();
    print_all_calibration_data();
    /*-------------ADC START---------------------------*/
    if (bsp_init_adc_system() != HAL_OK) {
        dev_vol.fault = 3;
        printf("ADC startup failed\r\n");
    }
    /*-------------ADC END---------------------------*/

    /*-------------DAC and LIMIT CURRENT START----------*/
    bsp_dac_init();
    LEVEL_SHIFT_ENABLE();

    /*-------------DAC and LIMIT CURRENT END------------*/
    /*-------------PWM START----------------*/
    bsp_backlight_set(1, 0);
    bsp_backlight_set(2, 0);

    bsp_lim_rst_set(1);
    /*-------------PWM END----------------*/
    /*-------------CCP START----------------*/
    // bsp_CCP_Init();
    // test_ccp();
    /*-------------CCP END----------------*/
    MIPI_CMD_INFO("------------- bsp init finish -------------\r\n");
}

void bsp_backlight_set(uint8_t channel, uint8_t level)
{
    GPIO_InitTypeDef gpio = {0};
    if (channel == 1)
    {
        if (htim1.Instance != NULL)
        {
            disableTim1CaptureCompareInterrupt();
            disableTim1PWMOutput();
        }
        if (level != 0)
        {
            bsp_led_pwm_init(level);
            /* Backlight is continuous, unlike enableTim1PWMOutput's burst
             * mode whose first update interrupt stops the timer. */
            __HAL_TIM_DISABLE_IT(&htim1, TIM_IT_UPDATE);
            __HAL_TIM_CLEAR_IT(&htim1, TIM_IT_UPDATE);
            HAL_TIMEx_PWMN_Start(&htim1, TIM_CHANNEL_3);
            return;
        }
        __HAL_RCC_GPIOE_CLK_ENABLE();
        gpio.Pin = LED_PWM_IN;
    }
    else
    {
        if (htim2.Instance != NULL) disableTim2PWMOutput();
        if (level != 0) { bsp_blasi_pwm_init(level); enableTim2PWMOutput(); return; }
        __HAL_RCC_GPIOA_CLK_ENABLE();
        gpio.Pin = PWM_BLASI;
    }
    GPIO_TypeDef *port = channel == 1 ? LED_PWM_IN_GPIO_Port : PWM_BLASI_GPIO_Port;
    HAL_GPIO_WritePin(port, gpio.Pin, GPIO_PIN_RESET);
    gpio.Mode = GPIO_MODE_OUTPUT_PP;
    gpio.Pull = GPIO_PULLDOWN;
    gpio.Speed = GPIO_SPEED_FREQ_LOW;
    HAL_GPIO_Init(port, &gpio);
}

/* duty is pin HIGH time in 0.01%; TIM1 CH3N is complementary. */
HAL_StatusTypeDef bsp_backlight_pwm(uint8_t channel, uint32_t frequency, uint16_t duty,
                                   uint32_t *clock, uint16_t *divider, uint16_t *period, uint16_t *high)
{
    if ((channel != 1 && channel != 2) || frequency < 1 || frequency > 1000000 || duty > 10000)
        return HAL_ERROR;
    RCC_ClkInitTypeDef clocks;
    uint32_t latency;
    HAL_RCC_GetClockConfig(&clocks, &latency);
    uint32_t clk = channel == 1 ? HAL_RCC_GetPCLK2Freq() : HAL_RCC_GetPCLK1Freq();
    uint32_t apb = channel == 1 ? clocks.APB2CLKDivider : clocks.APB1CLKDivider;
    if (apb != RCC_HCLK_DIV1) clk *= 2U;
    uint32_t div = (uint32_t)(((uint64_t)clk + (uint64_t)frequency * 65535U - 1U) /
                             ((uint64_t)frequency * 65535U));
    if (div < 1U) div = 1U;
    if (div > 65535U) return HAL_ERROR;
    uint64_t denominator = (uint64_t)frequency * div;
    uint32_t ticks = (uint32_t)(((uint64_t)clk + denominator / 2U) / denominator);
    if (ticks < 2U || ticks > 65535U) return HAL_ERROR;
    uint32_t high_ticks = (ticks * (uint32_t)duty + 5000U) / 10000U;
    bsp_backlight_set(channel, 0);
    *clock = clk; *divider = div; *period = ticks; *high = high_ticks;
    if (high_ticks == 0 || high_ticks == ticks)
    {
        HAL_GPIO_WritePin(channel == 1 ? LED_PWM_IN_GPIO_Port : PWM_BLASI_GPIO_Port,
                          channel == 1 ? LED_PWM_IN : PWM_BLASI,
                          high_ticks == 0 ? GPIO_PIN_RESET : GPIO_PIN_SET);
        return HAL_OK;
    }
    TIM_HandleTypeDef *timer = channel == 1 ? &htim1 : &htim2;
    HAL_TIM_IC_DeInit(timer);
    HAL_TIM_PWM_DeInit(timer);
    if (channel == 1)
    {
        TIM1_PWM_Init(ticks, div, ticks - high_ticks);
        /* Continuous hardware PWM: no interrupt on each PWM period. */
        return HAL_TIMEx_PWMN_Start(&htim1, TIM_CHANNEL_3);
    }
    else
    {
        TIM2_PWM_Init(ticks, div, high_ticks);
        return HAL_TIM_PWM_Start(&htim2, TIM_CHANNEL_4);
    }
    return HAL_OK;
}

void bsp_led_pwm_init(uint8_t pulse)
{
    HAL_TIM_IC_DeInit(&htim1);
    HAL_TIM_PWM_DeInit(&htim1);
    uint16_t arr = 1680;
    uint16_t psc = 1;
    uint16_t compare = (uint16_t)(((uint32_t)pulse * arr + 525U) / 1050U);
    // Recommended duty cycle: 1% (50% is especially bright)
    uint16_t pulses_num = 11000;
    printf("pulse value: %d, compare value: %d\r\n", pulse, compare);
    TIM1_PWM_Init(arr, psc, compare);
    printf("TIM1 PWM Init with ARR=%d, PSC=%d, Compare=%d, freq = %lu Hz\r\n", arr, psc, compare, 168000000UL / ((uint32_t)arr * psc));
    // TIM1_Generate_N_Pulses(pulses_num); // Not enabled
    printf("generate %d pulses\r\n", pulses_num);
    // 100 kHz, duty cycle resolution 1 / 1680 = 0.0595%
}
void bsp_blasi_pwm_init(uint8_t pulse)
{
    HAL_TIM_IC_DeInit(&htim2);
    HAL_TIM_PWM_DeInit(&htim2);
    uint16_t arr = 1050; // Period; duty cycle resolution: 1 / 1050 = 0.0952% (better than 0.1%)
    uint16_t psc = 15;   // Prescaler
    uint16_t pulses_num = 11000;
    TIM2_PWM_Init(arr, psc, pulse); // arr,psc,pulse f=168MHz/(arr+1)*(psc+1)    Max usable 28MHz: TIM1_PWM_Init(2,3), compare value set to 1, __HAL_TIM_SET_COMPARE(&htim1, LED_PWM_IN_CHANNEL, 1);;
    printf("TIM2 PWM Init with ARR=%d, PSC=%d, Pulse=%d, freq = %lu Hz\r\n", arr, psc, pulse, 168000000 / ((arr + 1) * (psc + 1)));
    // Recommended 10 kHz, duty cycle resolution 0.1%
}
void bsp_CCP_Init(void)
{
    TIM1_CCP_Init();
    MIPI_CMD_INFO("------------- bsp tim1 ccp init finish -------------\r\n");
}

/**
 * @brief Print system version information
 * @retval None
 */
static void bsp_print_version_info(void)
{
    MIPI_CMD_INFO("================================================\r\n");
    MIPI_CMD_INFO("MIPI CMD DEVICE Board System Information\r\n");
    MIPI_CMD_INFO("================================================\r\n");
    MIPI_CMD_INFO("Software Version: %d.%d.%d.%d\r\n",
                  sw_version[0], sw_version[1], sw_version[2], sw_version[3]);
    MIPI_CMD_INFO("Hardware Version: %d.%d.%d.%d\r\n",
                  hw_version[0], hw_version[1], hw_version[2], hw_version[3]);
}

/**
 * @brief Initialize ADC system (ADS1256)
 * @retval HAL_StatusTypeDef
 */
static HAL_StatusTypeDef bsp_init_adc_system(void)
{
    /* Configure ADS1256 device parameters */
    dev_vol.work_channel = 0;
    dev_vol.channel_en = 0b11111111; // sample all 8 channels
    dev_vol.auto_change_gear = 0;    /* Disable auto gear change */
#ifdef IC_POWER_BOARD_ADS1256
    dev_ic_power_board.work_channel = 0;
    dev_ic_power_board.channel_en = 0b11111111;
    dev_ic_power_board.auto_change_gear = 0;
#endif

#ifdef GEAR_FUNCTION
    /* Configure ADS1256 gear settings for 8 channels */
    for (uint8_t i = 0; i < 8; i++)
    {
        if (i == 3 || i == 4 || i == 6)
            dev_vol.sample_res_gear[i] = GEAR_mA;
    }
#endif
    /* Initialize ADS1256 */
    bsp_ads1256_init(&dev_vol);

#ifdef GEAR_FUNCTION
    /* Set sampling gear */
    bsp_select_sample_gear(dev_vol.sample_res_gear);
#endif
    if (bsp_ads1256_start_scan(&dev_vol) != BSP_OK)
        return HAL_ERROR;

    HAL_NVIC_SetPriority(EXTI2_IRQn, 5, 0);
    HAL_NVIC_EnableIRQ(EXTI2_IRQn); // ADC_DRDY_1 PA2
    MIPI_CMD_INFO("------------- bsp init ads1256 finish -------------\r\n");
    return HAL_OK;
}

// ANCHOR - FLASH STRESS TEST
static void bsp_test_spi_flash(void)
{
    MIPI_CMD_INFO("=== SPI Flash Stress Test Start ===\r\n");
    MIPI_CMD_INFO("Target: 32MB Flash, 4KB Sector-based Reliability Test\r\n");

    uint32_t test_cycles = 20;  // Number of test cycles
    uint32_t sector_count = 10; // Number of randomly selected sectors per cycle
    static uint8_t write_buf[Flash_SectorSize];
    static uint8_t read_buf[Flash_SectorSize];
    uint32_t total_errors = 0;
    uint32_t start_time = HAL_GetTick();

    for (uint32_t cycle = 1; cycle <= test_cycles; cycle++)
    {
        MIPI_CMD_INFO("Cycle [%lu/%lu] running...\r\n", cycle, test_cycles);

        for (uint32_t s = 0; s < sector_count; s++)
        {
            // Randomly pick a sector address (must be 4KB aligned)
            // Use HAL_GetTick() as a simple random source
            uint32_t random_val = (HAL_GetTick() * (s + 1) * cycle);
            uint32_t sector_addr = (random_val % (Flash_TotalSize / Flash_SectorSize)) * Flash_SectorSize;

            // 1. Erase the sector
            bsp_flash_erase_sector(sector_addr);

            // 2. Prepare a random/varying data pattern
            for (uint32_t i = 0; i < Flash_SectorSize; i++)
            {
                write_buf[i] = (uint8_t)(cycle + s + i);
            }

            // 3. Write the data
            // Note: the third parameter of bsp_flash_write is uint16_t; Flash_SectorSize is 4096 (OK)
            bsp_flash_write(write_buf, sector_addr, Flash_SectorSize);

            // 4. Read back and verify
            memset(read_buf, 0, Flash_SectorSize);
            bsp_flash_read(read_buf, sector_addr, Flash_SectorSize);

            // 5. Compare the data
            uint32_t sector_errors = 0;
            for (uint32_t i = 0; i < Flash_SectorSize; i++)
            {
                if (read_buf[i] != write_buf[i])
                {
                    sector_errors++;
                }
            }

            if (sector_errors > 0)
            {
                total_errors += sector_errors;
                MIPI_CMD_ERROR("Error at Sector 0x%08lX: %lu bytes mismatch!\r\n", sector_addr, sector_errors);
            }
        }
    }

    uint32_t end_time = HAL_GetTick();
    MIPI_CMD_INFO("=== Stress Test Finished ===\r\n");
    MIPI_CMD_INFO("Total Duration: %lu ms\r\n", end_time - start_time);
    MIPI_CMD_INFO("Total Tested Sectors: %lu\r\n", test_cycles * sector_count);
    if (total_errors == 0)
    {
        MIPI_CMD_INFO("Result: PASS (No errors detected)\r\n");
    }
    else
    {
        MIPI_CMD_ERROR("Result: FAIL (%lu total byte errors)\r\n", total_errors);
    }
}

// ANCHOR - DEMO PWM TEST FUNCTIONS
void test_pwm(void)
{
    bsp_led_pwm_init(10); // step1
    bsp_blasi_pwm_init(10);
    enableTim1PWMOutput(); // step2
    enableTim2PWMOutput();
    app_delay(5000);
    disableTim1PWMOutput();
    disableTim2PWMOutput();
    // 1% duty cycle for 5 s

    HAL_TIM_IC_DeInit(&htim1);
    HAL_TIM_PWM_DeInit(&htim1);
    HAL_TIM_IC_DeInit(&htim2);
    HAL_TIM_PWM_DeInit(&htim2);
    uint16_t arr = 1050; // Period; duty cycle resolution: 1 / 1050 = 0.0952% (better than 0.1%)
    uint16_t psc = 15;   // Prescaler
    uint16_t pulse = 30; // Compare value
    uint16_t pulses_num = 11000;
    TIM1_PWM_Init(arr, psc, pulse);
    TIM2_PWM_Init(arr, psc, pulse); // arr,psc,pulse f=168MHz/(arr+1)*(psc+1)    Max usable 28MHz: TIM1_PWM_Init(2,3), compare value set to 1, __HAL_TIM_SET_COMPARE(&htim1, LED_PWM_IN_CHANNEL, 1);;
    printf("TIM2 PWM Init with ARR=%d, PSC=%d, Pulse=%d, freq = %lu Hz\r\n", arr, psc, pulse, 168000000 / ((arr + 1) * (psc + 1)));
    enableTim1PWMOutput(); // step2
    enableTim2PWMOutput();
    app_delay(5000);
    disableTim1PWMOutput();
    disableTim2PWMOutput();
    // 3% duty cycle for 5 s

    HAL_TIM_IC_DeInit(&htim1);
    HAL_TIM_PWM_DeInit(&htim1);
    HAL_TIM_IC_DeInit(&htim2);
    HAL_TIM_PWM_DeInit(&htim2);
    arr = 1050; // Period; duty cycle resolution: 1 / 1050 = 0.0952% (better than 0.1%)
    psc = 15;   // Prescaler
    pulse = 50; // Compare value
    pulses_num = 11000;
    TIM1_PWM_Init(arr, psc, pulse);
    TIM2_PWM_Init(arr, psc, pulse); // arr,psc,pulse f=168MHz/(arr+1)*(psc+1)    Max usable 28MHz: TIM1_PWM_Init(2,3), compare value set to 1, __HAL_TIM_SET_COMPARE(&htim1, LED_PWM_IN_CHANNEL, 1);;
    printf("TIM2 PWM Init with ARR=%d, PSC=%d, Pulse=%d, freq = %lu Hz\r\n", arr, psc, pulse, 168000000 / ((arr + 1) * (psc + 1)));
    enableTim1PWMOutput(); // step2
    enableTim2PWMOutput();
    app_delay(5000);
    disableTim1PWMOutput();
    disableTim2PWMOutput();
    // 5% duty cycle for 5 s
}
// ANCHOR - DEMO CCP TEST FUNCTIONS
void test_ccp(void)
{
    bsp_CCP_Init();                      // step1
    enableTim1CaptureCompareInterrupt(); // step2
    app_delay(5000);
    disableTim1CaptureCompareInterrupt(); // step3
}

void cali_zero(void)
{
    printf("\r\n==================================================\r\n");
    printf(" Start self-test (Zero Calibration)...\r\n");
    printf(" Please wait...\r\n");
    printf("==================================================\r\n");

    uint8_t ads1256_ch_index;
    uint8_t d_trigger_ch_index;
    extern const uint8_t sample_vol_map[15][2];
    extern const uint8_t sample_cur_map[11][2];
    float gain, offset;

    uint8_t data_type = 1; // cur
    for (int8_t gear = 1; gear >= 0; gear--)
    {
        if (gear == GEAR_uA && bsp_lim_is_enabled())
            continue; /* Do not calibrate the uA slot using an inhibited relay. */
        bsp_rly_gear_set_all(gear);
        for (uint8_t usr_idx = 0; usr_idx < 8; usr_idx++)
        {
            if (data_type == 0) // Voltage
            {
                ads1256_ch_index = sample_vol_map[usr_idx][0];
                d_trigger_ch_index = sample_vol_map[usr_idx][1];
            }
            else if (data_type == 1) // Current
            {
                ads1256_ch_index = sample_cur_map[usr_idx][0];
                d_trigger_ch_index = sample_cur_map[usr_idx][1];
            }
            HAL_NVIC_DisableIRQ(EXTI2_IRQn); // Temporarily disable the sampling IRQ while switching the sample channel
            if (ads1256_ch_index == 0 && d_trigger_ch_index != 0xff)
                bsp_ads1256_ch0_select(d_trigger_ch_index);
            else if (ads1256_ch_index == 1 && d_trigger_ch_index != 0xff)
                bsp_ads1256_ch1_select(d_trigger_ch_index);
            else if (ads1256_ch_index == 2 && d_trigger_ch_index != 0xff)
                bsp_ads1256_ch2_select(d_trigger_ch_index);
            HAL_NVIC_EnableIRQ(EXTI2_IRQn); // Re-enable the sampling IRQ after switching the sample channel
            if (ads1256_ch_index < 3 && d_trigger_ch_index != 0xff)
            {
                uint32_t t0 = HAL_GetTick();
                while (latest_sample_ch_sel[ads1256_ch_index] != d_trigger_ch_index)
                {
                    if ((HAL_GetTick() - t0) >= 2000U) // Wait at most 2 s
                    {
                        M_SPI_INFO("SINGLE_VOL_GET timeout\r\n");
                        break;
                    }
                    bsp_delay_ms(1);
                }
            }
            for (uint8_t i = 0; i < 8; i++)
                wait_adc_one_round(200);     // Wait for eight fresh ADC results
            HAL_NVIC_DisableIRQ(EXTI2_IRQn); // Disable the sampling IRQ while updating calibration values
            sel_cali_param(ads1256_ch_index, d_trigger_ch_index, &offset, &gain);
            offset = -latest_sample_raw_data[ads1256_ch_index] * gain;
            set_cali_param(ads1256_ch_index, d_trigger_ch_index, offset, gain);
            HAL_NVIC_EnableIRQ(EXTI2_IRQn); // Re-enable the sampling IRQ after updating calibration values
        }
    }
    bsp_rly_gear_set_all(GEAR_mA);
    printf("\r\n==================================================\r\n");
    printf(" Self-test finished. System ready.\r\n");
    printf("==================================================\r\n\r\n");
}

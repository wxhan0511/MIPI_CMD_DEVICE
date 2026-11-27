//
// Created by xuebin on 24-8-16.
//

#include "bsp_ads1256.h"
#include "bsp_ads1256_ctl.h"
#include "bsp_channel_sel.h"
#include "bsp.h"
#include "bsp_dwt.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <tgmath.h>

#include "main.h"

ads1256_dev_t dev_vol = {
    .cs_group = ADC_SPI_CS1_GPIO_Port,
    .cs_pin = ADC_SPI_CS1_Pin,
    .drdy_group = ADC_DRDY1_GPIO_Port,
    .drdy_pin = ADC_DRDY1_Pin,
    .cs_control = HAL_GPIO_WritePin,
    .read_reg = bsp_ads1256_read_reg,
    .write_reg = bsp_ads1256_write_reg,
    .read_byte = bsp_ads1256_read_byte,
    .write_byte = bsp_ads1256_write_byte,
    .channel_en = 0,
    .work_mode = NORMAL_MODE,
    .work_channel = 0,
    .sample_res_gear = {0, 0, 0, 0, 0, 0, 0, 0},
    .step_cnt = 1,
    .sample_cnt = 0,
    .r_en = 0,
    .res_cali_en = 1,
};

ads1256_dev_t dev_cur = {
    .cs_group = ADC_SPI_CS1_GPIO_Port,
    .cs_pin = ADC_SPI_CS1_Pin,
    .drdy_group = ADC_DRDY1_GPIO_Port,
    .drdy_pin = ADC_DRDY1_Pin,
    .cs_control = HAL_GPIO_WritePin,
    .read_reg = bsp_ads1256_read_reg,
    .write_reg = bsp_ads1256_write_reg,
    .read_byte = bsp_ads1256_read_byte,
    .write_byte = bsp_ads1256_write_byte,
    .channel_en = 0,
    .work_mode = NORMAL_MODE,
    .work_channel = 0,
    .sample_res_gear = {0, 0, 0, 0, 0, 0, 0, 0},
    .step_cnt = 1,
    .sample_cnt = 0,
};

#define ADC_DRDY() HAL_GPIO_ReadPin(handle->drdy_group, handle->drdy_pin)

/* SPI1 is dedicated to the ADC. TIM6 cannot preempt DRDY, so use a cycle
 * deadline plus a finite spin budget rather than HAL tick-based waits.
 * Receive clocks send zero instead of the caller's receive-buffer contents. */
static HAL_StatusTypeDef adc_spi_transfer(const uint8_t *tx, uint8_t *rx, uint16_t count)
{
    const uint32_t start = DWT->CYCCNT;
    const uint32_t budget = SystemCoreClock / 1000U;
    uint32_t spins = SystemCoreClock / 1000U;
    if (hspi1.State != HAL_SPI_STATE_READY) return HAL_BUSY;
    __HAL_SPI_ENABLE(&hspi1);
    __HAL_SPI_CLEAR_OVRFLAG(&hspi1);
    for (uint16_t i = 0; i < count; ++i) {
        while (!(SPI1->SR & SPI_SR_TXE)) {
            if (!spins-- || (uint32_t)(DWT->CYCCNT - start) >= budget) goto timeout;
        }
        *(__IO uint8_t *)&SPI1->DR = tx ? tx[i] : 0U;
        while (!(SPI1->SR & SPI_SR_RXNE)) {
            if (!spins-- || (uint32_t)(DWT->CYCCNT - start) >= budget) goto timeout;
        }
        const uint8_t byte = *(__IO uint8_t *)&SPI1->DR;
        if (rx) rx[i] = byte;
    }
    while (SPI1->SR & SPI_SR_BSY) {
        if (!spins-- || (uint32_t)(DWT->CYCCNT - start) >= budget) goto timeout;
    }
    return HAL_OK;
timeout:
    __HAL_SPI_DISABLE(&hspi1);
    __HAL_SPI_CLEAR_OVRFLAG(&hspi1);
    return HAL_TIMEOUT;
}
/**
 * @brief Wait for the ADS1256 data-ready (DRDY) signal to go low
 * @param handle ADS1256 device handle
 */
static void bsp_ads1256_wait_drdy(const ads1256_dev_t *handle)
{
    if (handle->work_mode == NORMAL_MODE)
    {
        uint32_t i = 40000000;
        while (ADC_DRDY())
        {
            if (i-- == 0)
            {
                printf("Wait DRDY timeout\r\n");
                break;
            }
        }
    }
}
/**
 * @brief Write one byte of data to the ADS1256 via SPI
 * @param handle ADS1256 device handle
 * @param data Data to write
 * @retval BSP_OK/BSP_ERROR
 */
BSP_STATUS bsp_ads1256_write_byte(const ads1256_dev_t *handle, uint8_t data)
{
    const HAL_StatusTypeDef status = adc_spi_transfer(&data, NULL, 1);
    if (status != HAL_OK)
    {
        return BSP_ERROR;
    }
    return BSP_OK;
}
/**
 * @brief Read one byte of data from the ADS1256 via SPI
 * @param handle ADS1256 device handle
 * @param data Pointer to the read data
 * @retval BSP_OK/BSP_ERROR
 */
BSP_STATUS bsp_ads1256_read_byte(const ads1256_dev_t *handle, uint8_t *data)
{
    const HAL_StatusTypeDef status = adc_spi_transfer(NULL, data, 1);
    if (status != HAL_OK)
    {
        return BSP_ERROR;
    }
    return BSP_OK;
}
/**
 * @brief Read the content of ADS1256 registers
 * @param handle ADS1256 device handle
 * @param first_cmd Start register address
 * @param read_data Pointer to the read data
 * @param reg_num Number of registers to read
 * @retval BSP_OK/BSP_ERROR
 */
BSP_STATUS bsp_ads1256_read_reg(const ads1256_dev_t *handle, const uint8_t first_cmd, uint8_t *read_data,
                                const uint8_t reg_num)
{
    uint8_t send_data[2];
    send_data[0] = CMD_RREG | (first_cmd & 0x0f);
    send_data[1] = reg_num - 1;

    handle->cs_control(handle->cs_group, handle->cs_pin, 0);

    HAL_StatusTypeDef status = adc_spi_transfer(send_data, NULL, 2);
    if (status == HAL_OK)
    {
        bsp_delay_us(7); /* RREG t6: at least 50 ADC clock cycles at 7.68 MHz. */
        status = adc_spi_transfer(NULL, read_data, reg_num);
    }

    handle->cs_control(handle->cs_group, handle->cs_pin, 1);

    return status == HAL_OK ? BSP_OK : BSP_ERROR;
}
/**
 * @brief Write ADS1256 registers
 * @param handle ADS1256 device handle
 * @param first_cmd Start register address
 * @param write_data Pointer to the data to write
 * @param reg_num Number of registers to write
 * @retval BSP_OK/BSP_ERROR
 */
BSP_STATUS bsp_ads1256_write_reg(const ads1256_dev_t *handle, const uint8_t first_cmd, const uint8_t *write_data,
                                 const uint8_t reg_num)
{
    uint8_t send_data[reg_num + 2];
    send_data[0] = CMD_WREG | (first_cmd & 0x0f);
    send_data[1] = reg_num - 1U; /* ADS1256 encodes the count minus one. */
    memcpy(&send_data[2], write_data, reg_num);

    handle->cs_control(handle->cs_group, handle->cs_pin, 0);

    const HAL_StatusTypeDef status = adc_spi_transfer(send_data, NULL, 2 + reg_num);

    handle->cs_control(handle->cs_group, handle->cs_pin, 1);

    if (status != HAL_OK)
    {
        return BSP_ERROR;
    }
    return BSP_OK;
}
/**
 * @brief Reset and initialize the ADS1256 chip, performing self-calibration and register configuration
 * @param handle ADS1256 device handle
 */
void bsp_ads1256_init(const ads1256_dev_t *handle)
{
    uint8_t data[5];
    GPIO_InitTypeDef GPIO_InitStruct = {0};

    GPIO_InitStruct.Pin = ADC_DRDY1_Pin;
    GPIO_InitStruct.Mode = GPIO_MODE_IT_FALLING;
    GPIO_InitStruct.Pull = GPIO_PULLUP;
    HAL_GPIO_Init(ADC_DRDY1_GPIO_Port, &GPIO_InitStruct);

    // ADC_Reset PA0
    HAL_GPIO_WritePin(ADC_RESET_GPIO_Port, ADC_RESET_Pin, GPIO_PIN_SET);
    HAL_GPIO_WritePin(ADC_RESET_GPIO_Port, ADC_RESET_Pin, GPIO_PIN_RESET);
    HAL_GPIO_WritePin(ADC_RESET_GPIO_Port, ADC_RESET_Pin, GPIO_PIN_SET);

    HAL_GPIO_WritePin(handle->cs_group, handle->cs_pin, GPIO_PIN_SET);

    bsp_delay_ms(100);

    bsp_ads1256_wait_drdy(handle);
    //  read ads1256 reg status
    handle->read_reg(handle, REG_STATUS, &data[0], 5);
    ADS1256_DEBUG("ADS1256 REG_STATUS:0x%02X\r\n", data[0]);
    ADS1256_DEBUG("ADS1256 REG_MUX:0x%02X\r\n", data[1]);
    ADS1256_DEBUG("ADS1256 REG_ADCON:0x%02X\r\n", data[2]);
    ADS1256_DEBUG("ADS1256 REG_DRATE:0x%02X\r\n", data[3]);
    ADS1256_DEBUG("ADS1256 REG_IO:0x%02X\r\n", data[4]);
    handle->cs_control(handle->cs_group, handle->cs_pin, 0);

    handle->write_byte(handle, CMD_SELFCAL);

    handle->cs_control(handle->cs_group, handle->cs_pin, 1);

    bsp_delay_ms(100);

    // wait ready
    bsp_ads1256_wait_drdy(handle);

    data[0] = 0x04;
    data[1] = 0x08;
    data[2] = 0x00;
    data[3] = 0x23; // Fixed 10 SPS, gain x1.
    data[4] = 0x00;
    handle->write_reg(handle, 0x00, data, 5);
    bsp_delay_us(10); /* Let DRDY assert busy for the automatic calibration. */
    bsp_ads1256_wait_drdy(handle);
    handle->read_reg(handle, REG_STATUS, &data[0], 5);
    bsp_delay_ms(100);
}
/**
 * @brief Read the 24-bit conversion result of the ADS1256 and perform sign extension
 * @param handle ADS1256 device handle
 * @param val Pointer to the conversion result
 * @retval BSP_OK/BSP_ERROR
 */
BSP_STATUS bsp_ads1256_read_data(const ads1256_dev_t *handle, int32_t *val)
{
    uint8_t read_data[3] = {0, 0, 0};
    uint32_t convert_data = 0;
    if (handle == NULL)
    {
        return BSP_ERROR;
    }

    handle->cs_control(handle->cs_group, handle->cs_pin, 0);

    BSP_STATUS status = handle->write_byte(handle, CMD_RDATA);

    bsp_delay_us(7);

    status |= handle->read_byte(handle, &read_data[2]);
    status |= handle->read_byte(handle, &read_data[1]);
    status |= handle->read_byte(handle, &read_data[0]);

    handle->cs_control(handle->cs_group, handle->cs_pin, 1);

    convert_data = (read_data[2] << 16) | (read_data[1] << 8) | read_data[0];
    //
    if (convert_data & 0x800000)
    {
        convert_data += 0xFF000000;
    }

    *val = (int32_t)convert_data;
    return status;
}
/**
 * @brief Configure the ADS1256 gain and sample rate (not implemented)
 * @param gain Gain
 * @param sps Sample rate
 */
void bsp_ads1256_config(ADS1256_GAIN gain, ADS1256_SPS sps)
{
    // wait ready
    //  bsp_ads1256_wait_drdy(handle);
}
/**
 * @brief Read the ADS1256 chip ID
 * @param handle ADS1256 device handle
 * @param id Pointer to the read ID
 * @retval BSP_OK/BSP_ERROR
 */
BSP_STATUS bsp_ads1256_read_id(const ads1256_dev_t *handle, uint8_t *id)
{
    uint8_t reg_val = 0;

    // wait ready
    bsp_ads1256_wait_drdy(handle);

    const BSP_STATUS ret = handle->read_reg(handle, REG_STATUS, &reg_val, 1);
    *id = reg_val;
    return ret;
}

/**
 * @brief Set the ADS1256 to single-ended sampling mode and select the sampling channel
 * @param handle ADS1256 device handle
 * @param channel Channel number 0-7
 * @retval BSP_OK/BSP_ERROR
 */
BSP_STATUS bsp_ads1256_set_single_channel(const ads1256_dev_t *handle, const uint8_t channel)
{
    if (channel > 7)
        return BSP_ERROR;

    const uint8_t data = channel << 4 | 0x08;
    const BSP_STATUS status = bsp_ads1256_write_reg(handle, REG_MUX, &data, 1);
    return status;
}
/**
 * @brief Enable the ADS1256 interrupt (not implemented)
 * @param handle ADS1256 device handle
 */
void bsp_ads1256_irq_enable(const ads1256_dev_t *handle)
{
}

/**
 * @brief Set the channel enable bits for sampling
 * @param handle ADS1256 device handle
 * @param channel_en Channel enable bits
 */
void bsp_ads1256_set_sample_channel(ads1256_dev_t *handle, const uint8_t channel_en)
{
    handle->channel_en = channel_en;
}

/**
 * @brief Get the enable bits of the currently sampled channels
 * @param handle ADS1256 device handle
 * @retval Channel enable bits
 */
uint8_t bsp_ads1256_get_sample_channel(const ads1256_dev_t *handle)
{
    return handle->channel_en;
}

BSP_STATUS bsp_ads1256_start_scan(ads1256_dev_t *handle)
{
    if (handle == NULL || handle->channel_en == 0U)
        return BSP_ERROR;

    uint8_t first_channel = handle->work_channel;
    if (first_channel >= 8U || (handle->channel_en & (1U << first_channel)) == 0U)
    {
        first_channel = 0U;
        while ((handle->channel_en & (1U << first_channel)) == 0U)
            first_channel++;
    }

    uint8_t adcon = 0xffU;
    if (handle->read_reg(handle, REG_ADCON, &adcon, 1) != BSP_OK ||
        adcon != GAIN_1 ||
        bsp_ads1256_set_single_channel(handle, first_channel) != BSP_OK)
        return BSP_ERROR;

    handle->work_channel = first_channel;
    handle->last_channel = first_channel;
    handle->step_cnt = 0U;
    memset(handle->ranges, 0, sizeof(handle->ranges));
    handle->applied_gain = adcon;
    handle->path = 0xff;
    handle->gear_epoch = adc_gear_epoch;
    handle->mux_epoch = adc_ch1_epoch;
    handle->voltage_mux_epoch = adc_ch0_epoch;
    handle->calibrating = handle->retry_config = 0;
    handle->discard_remaining = 0;
    handle->config_failures = handle->fault = 0;
    if (bsp_ads1256_sync_wakeup(handle) != BSP_OK) return BSP_ERROR;
    __HAL_GPIO_EXTI_CLEAR_IT(handle->drdy_pin);
    return BSP_OK;
}
/**
 * @brief Read the completed channel and immediately start the next conversion
 * @param handle ADS1256 device handle
 */
static uint8_t current_path(uint8_t channel)
{
    static const uint8_t mux_path[8] = {0xff, 0xff, 6, 7, 8, 9, 10, 4};
    if (channel == 1U && ch1_flag < 8U) return mux_path[ch1_flag];
    if (channel >= 3U && channel <= 6U) return channel - 3U;
    return channel == 7U ? 5U : 0xff;
}

static uint8_t conversion_average_count(uint8_t channel)
{
    (void)channel;
    return 1U; /* All inputs publish one settled conversion, no averaging. */
}

/* Only the DRDY scanner writes ADCON. STATUS.ACAL is enabled: after a gain
 * change wait for DRDY, then restart the filter before accepting a sample. */
static void prepare_conversion(ads1256_dev_t *h, uint8_t channel, uint8_t force_sync)
{
    const uint8_t path = h->precision_applied ? current_path(channel) : 0xff;
    /* Diagnostic: disable gain ranging in both sampling profiles. */
    const uint8_t gain = GAIN_1;
    if (force_sync || channel != h->work_channel || path != h->path ||
        gain != h->applied_gain || h->retry_config) {
        h->discard_remaining = gain == GAIN_64 ? 8U : 0U;
    }
    if (gain != h->applied_gain || h->retry_config) {
        /* All non-PGA ADCON fields are zero in this board's initialization. */
        const uint8_t regs[] = {(uint8_t)((channel << 4) | 8U), gain};
        if (h->write_reg(h, REG_MUX, regs, 2) != BSP_OK) {
            h->fault = 1;
            return;
        }
        h->applied_gain = gain;
        h->calibrating = 1;
    } else if (channel != h->work_channel || force_sync) {
        if (channel != h->work_channel && bsp_ads1256_set_single_channel(h, channel) != BSP_OK) {
            h->fault = 1;
            return;
        }
        if (bsp_ads1256_sync_wakeup(h) != BSP_OK) {
            h->fault = 1;
            return;
        }
    }
    h->retry_config = 0;
    h->work_channel = channel;
    h->path = path;
    h->mux_epoch = adc_ch1_epoch;
    h->voltage_mux_epoch = adc_ch0_epoch;
}

void bsp_ads1256_irq_handle(ads1256_dev_t *handle)
{
    if (handle == NULL || handle->channel_en == 0U || handle->fault)
        return;

#if defined(ADC_TEST_AVDD_ONLY)
    /* Discard any startup conversion from another input. Thereafter keep
     * CH1 running continuously, irrespective of normal scan masks. */
    if (handle->work_channel != 1U) {
        memset(handle->sample_cnt, 0, sizeof(handle->sample_cnt));
        prepare_conversion(handle, 1U, 1);
        return;
    }
#endif

    const uint8_t current_channel = handle->work_channel;
    if (current_channel >= 8U)
        return;

    /* The DRDY scanner is the sole register writer during runtime. Discard
     * the old conversion and reset averaging/ranges at each mode boundary. */
    if (handle->precision_requested != handle->precision_applied) {
        const uint8_t precision = handle->precision_requested;
        const uint8_t regs[] = {
            (uint8_t)((current_channel << 4) | 8U), GAIN_1,
            0x23U /* Fixed 10 SPS in all profiles. */
        };
        if (handle->write_reg(handle, REG_MUX, regs, 3) != BSP_OK) {
            handle->fault = 1;
            return;
        }
        memset(handle->sample_cnt, 0, sizeof(handle->sample_cnt));
        memset(handle->ranges, 0, sizeof(handle->ranges));
        handle->applied_gain = GAIN_1;
        handle->path = 0xff;
        handle->discard_remaining = 0;
        handle->retry_config = 0;
        handle->calibrating = 1; /* Wait for ACAL, then SYNC before publishing. */
        handle->precision_applied = precision;
        return;
    }

    if (handle->gear_epoch != adc_gear_epoch || (adc_gear_epoch & 1U)) {
        memset(handle->ranges, 0, sizeof(handle->ranges));
        handle->gear_epoch = adc_gear_epoch;
        handle->sample_cnt[current_channel] = 0;
        prepare_conversion(handle, current_channel, 1);
        return;
    }
    if (handle->calibrating) {
        uint8_t regs[2] = {0xffU, 0xffU};
        /* After ACAL's DRDY, check both MUX and ADCON before accepting data.
         * HAL_SPI_Transmit only confirms that the MCU sent the bytes. */
        if (handle->read_reg(handle, REG_MUX, regs, 2) != BSP_OK ||
            regs[0] != (uint8_t)((current_channel << 4) | 8U) ||
            regs[1] != handle->applied_gain) {
            if (++handle->config_failures >= 3U) {
                handle->fault = 2;
                return;
            }
            handle->retry_config = 1;
        } else handle->config_failures = 0;
    }
    const uint8_t expected_path = handle->precision_applied ? current_path(current_channel) : 0xff;
    if (handle->calibrating || handle->retry_config || handle->path != expected_path ||
        (current_channel == 1U && handle->mux_epoch != adc_ch1_epoch) ||
        (current_channel == 0U && (handle->voltage_mux_epoch != adc_ch0_epoch ||
                                  (adc_ch0_epoch & 1U)))) {
        handle->calibrating = 0;
        handle->sample_cnt[current_channel] = 0;
        prepare_conversion(handle, current_channel, 1);
        return;
    }

    const uint8_t average_count = conversion_average_count(current_channel);
    uint8_t sample_index = handle->sample_cnt[current_channel];
    if (sample_index >= average_count)
        sample_index = 0U;

    if (bsp_ads1256_read_data(handle, &handle->data_buffer[current_channel][sample_index]) == BSP_OK)
    {
        if (handle->discard_remaining) {
            --handle->discard_remaining;
            handle->sample_cnt[current_channel] = 0;
            return; /* Hold this input; do not publish or train the range selector. */
        }
        /* Fixed x1: no autorange updates or pending-gain publication gate. */
        sample_index++;
        handle->sample_cnt[current_channel] = sample_index;
        if (sample_index >= average_count)
        {
            double sum = 0.0;
            for (uint8_t i = 0; i < average_count; i++)
                sum += handle->data_buffer[current_channel][i];

            handle->data_buffer_avg[current_channel] = sum / average_count;
            handle->sample_cnt[current_channel] = 0U;
            const double raw_data = handle->data_buffer_avg[current_channel] * ADC_RATIO * 0.000001 /
                                    (1U << handle->applied_gain);

            /* A zero averaged code is an invalid conversion frame during
             * ADS1256 mux settling. Do not publish it as a real rail value;
             * otherwise VCC can be overwritten with 0 mV intermittently. */
            if (raw_data != 0.0)
                raw_data_queue_push(raw_data, current_channel);
        }
        else
        {
            /* Keep this input selected until the mA batch is complete.
             * MUX/gear epoch checks above discard interrupted batches. */
            return;
        }
    } else {
        handle->fault = 1;
        handle->sample_cnt[current_channel] = 0;
        return;
    }

    uint8_t next_channel = current_channel;
#if !defined(ADC_TEST_AVDD_ONLY)
    do
    {
        next_channel = (next_channel + 1U) & 0x07U;
    } while ((handle->channel_en & (1U << next_channel)) == 0U);
#endif

    handle->last_channel = current_channel;
    /* RDATA does not stop continuous conversions. When only one channel is
     * enabled, leave its MUX/filter running instead of restarting every DRDY.
     * A changed enable mask still takes the normal channel-switch path. */
    prepare_conversion(handle, next_channel, 0);
}

/**
 * @brief Send the SYNC and WAKEUP commands to the ADS1256
 * @param handle ADS1256 device handle
 */
BSP_STATUS bsp_ads1256_sync_wakeup(const ads1256_dev_t *handle)
{
    handle->cs_control(handle->cs_group, handle->cs_pin, 0);
    BSP_STATUS status = handle->write_byte(handle, CMD_SYNC);
    bsp_delay_us(5);

    if (status == BSP_OK) status = handle->write_byte(handle, CMD_WAKEUP);
    handle->cs_control(handle->cs_group, handle->cs_pin, 1);
    bsp_delay_us(25);
    return status;
}

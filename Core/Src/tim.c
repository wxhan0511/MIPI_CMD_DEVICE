/* USER CODE BEGIN Header */
/**
 ******************************************************************************
 * @file    tim.c
 * @brief   This file provides code for the configuration
 *          of the TIM instances.
 ******************************************************************************
 * @attention
 *
 * Copyright (c) 2025 STMicroelectronics.
 * All rights reserved.
 *
 * This software is licensed under terms that can be found in the LICENSE file
 * in the root directory of this software component.
 * If no LICENSE file comes with this software, it is provided AS-IS.
 *
 ******************************************************************************
 */
/* USER CODE END Header */
/* Includes ------------------------------------------------------------------*/
#include "tim.h"
#include "stm32f4xx_hal_tim_ex.h"
#include <math.h>
#include <stdio.h>
/* Private variables ---------------------------------------------------------*/
/* Timer handler declaration */
TIM_HandleTypeDef htim1;
TIM_HandleTypeDef htim2;
TIM_HandleTypeDef htim3;
TIM_HandleTypeDef htim8;
/* Timer Input Capture Configuration Structure declaration */
TIM_IC_InitTypeDef sConfig;
/* Slave configuration structure */
TIM_SlaveConfigTypeDef sSlaveConfig;
/* Captured value, duty cycle and frequency; volatile for cross-task visibility */
volatile uint32_t uwDutyCycle = 0;
volatile uint32_t uwFrequency = 0;
volatile uint8_t get_freq_flag = 0;
static volatile uint32_t tim1_ovf_cnt = 0U;
float measured_frequency_hz = 0.0f;
float measured_duty_percent = NAN;
uint8_t measured_duty_status = 2;

#define DUTY_SAMPLE_COUNT 16U
static volatile uint8_t duty_active, duty_error, duty_count;
static volatile uint32_t duty_period[DUTY_SAMPLE_COUNT], duty_high[DUTY_SAMPLE_COUNT];
static uint32_t duty_rise, duty_fall;
static uint8_t duty_have_rise, duty_have_fall, duty_discard;

static void duty_edge(uint32_t timestamp, uint8_t rising)
{
  if (!rising)
  {
    if (duty_have_rise)
    {
      if (duty_have_fall)
        duty_error = 1;
      duty_fall = timestamp;
      duty_have_fall = 1;
    }
    return;
  }
  if (duty_have_rise)
  {
    uint32_t period = timestamp - duty_rise;
    uint32_t high = duty_fall - duty_rise;
    if (!duty_have_fall || period == 0 || high == 0 || high >= period)
      duty_error = 1;
    else if (duty_discard)
      duty_discard--;
    else if (duty_count < DUTY_SAMPLE_COUNT)
    {
      duty_period[duty_count] = period;
      duty_high[duty_count] = high;
      duty_count++;
    }
  }
  duty_rise = timestamp;
  duty_have_rise = 1;
  duty_have_fall = 0;
}

/* Both TIM1 IRQ vectors use one snapshot, including pending overflow.
 * Equal IRQ priorities prevent the two handlers from nesting. */
int TIM1_Duty_IRQHandler(void)
{
  if (!duty_active)
    return 0;
  uint32_t sr = TIM1->SR;
  // Do not acknowledge a new capture absent from the status snapshot.
  uint32_t fall = (sr & TIM_SR_CC1IF) ? TIM1->CCR1 : 0;
  uint32_t rise = (sr & TIM_SR_CC2IF) ? TIM1->CCR2 : 0;
  uint32_t now = TIM1->CNT;
  uint32_t base = tim1_ovf_cnt * 65536U;
  if ((sr | TIM1->SR) & (TIM_SR_CC1OF | TIM_SR_CC2OF))
    duty_error = 1;
  // Reading SR then CCR clears capture flags; clear only sampled UIF/OF.
  TIM1->SR = ~(sr & (TIM_SR_UIF | TIM_SR_CC1OF | TIM_SR_CC2OF));
  if (sr & TIM_SR_UIF)
  {
    if (fall <= now) fall += 65536U;
    if (rise <= now) rise += 65536U;
    tim1_ovf_cnt++;
  }
  fall += base;
  rise += base;
  if ((sr & (TIM_SR_CC1IF | TIM_SR_CC2IF)) == (TIM_SR_CC1IF | TIM_SR_CC2IF))
  {
    if ((int32_t)(fall - rise) < 0)
    {
      duty_edge(fall, 0);
      duty_edge(rise, 1);
    }
    else
    {
      duty_edge(rise, 1);
      duty_edge(fall, 0);
    }
  }
  else if (sr & TIM_SR_CC1IF) duty_edge(fall, 0);
  else if (sr & TIM_SR_CC2IF) duty_edge(rise, 1);
  if (duty_error || duty_count >= DUTY_SAMPLE_COUNT)
  {
    TIM1->DIER = 0;
    TIM1->CR1 &= ~TIM_CR1_CEN;
  }
  return 1;
}

/* Supports duty-cycle computation across overflow */
static volatile uint32_t last_ccr1 = 0U;
static volatile uint32_t last_ccr1_ovf = 0U;
static volatile uint8_t last_ccr1_valid = 0U;

/* Timer mode and overflow counting */

/* Raw capture data record */
typedef struct
{
  uint32_t cc1;
  uint32_t ovf1;
  uint32_t cc2;
  uint32_t ovf2;
} TIM1_RawCapture_t;

#define MAX_SAMPLES 10
static volatile TIM1_RawCapture_t capture_buffer[MAX_SAMPLES];
static volatile uint8_t raw_sample_idx = 0;

enum
{
  TIM1_MODE_IDLE = 0,
  TIM1_MODE_CAP_MEAS = 1,
  TIM1_MODE_PWM_BURST = 2
};
static volatile uint8_t tim1_mode = TIM1_MODE_IDLE;
#define DUTY_MEASURE_MAX_HZ 80000U // Duty cycle forced to 0 above 80 kHz

void TIM1_CCP_Init(void)
{
  HAL_TIM_PWM_DeInit(&htim1); // Stop all PWM
  HAL_TIM_IC_DeInit(&htim1);  // Stop all input capture
  /*##-1- Configure the TIM peripheral #######################################*/
  /* Set TIMx instance */
  htim1.Instance = TIM1; // APB2 max 84 MHz, APB1 max 42 MHz (see CubeIDE clock config); TIM1 can reach up to 168 MHz

  /* Initialize TIMx peripheral as follow:
       + Period = 0xFFFF
       + Prescaler = 0
       + ClockDivision = 0
       + Counter direction = Up
  */
  htim1.Init.Period = 0xFFFF; // 65535: max measurable time = 65536 * (1 / 168,000,000) ~ 0.39 ms; the signal period must not exceed this, i.e. the signal frequency must be > ~2600 Hz
  htim1.Init.Prescaler = 0;   // TIM1 counting clock 168 MHz: fcnt = 168 MHz / (Prescaler + 1). Prescaler = 0 means no division, giving the highest time resolution for high-frequency measurement.
  htim1.Init.CounterMode = TIM_COUNTERMODE_UP;
  htim1.Init.AutoReloadPreload = TIM_AUTORELOAD_PRELOAD_DISABLE;
  if (HAL_TIM_IC_Init(&htim1) != HAL_OK) // This timer is used mainly for input capture
  {
    /* Initialization Error */
    Error_Handler(__FILE__, __LINE__);
  }

  /*##-2- Configure the Input Capture channels ###############################*/
  /* Common configuration */
  sConfig.ICPrescaler = TIM_ICPSC_DIV1; // Input capture prescaler: DIV1 captures on every valid edge
  sConfig.ICFilter = 0;                 // Input filter: 0 means no filtering (fastest response, less noise immunity)

  /* Configure the Input Capture of channel 1 */
  sConfig.ICPolarity = TIM_ICPOLARITY_FALLING;      // Channel 1 captures the falling edge
  sConfig.ICSelection = TIM_ICSELECTION_INDIRECTTI; // Channel 1 uses the indirect input (TI2); one of the key settings for PWM measurement
  if (HAL_TIM_IC_ConfigChannel(&htim1, &sConfig, TIM_CHANNEL_1) != HAL_OK)
  {
    /* Configuration Error */
    Error_Handler(__FILE__, __LINE__);
  }

  /* Configure the Input Capture of channel 2 */
  sConfig.ICPolarity = TIM_ICPOLARITY_RISING;     // Channel 2 captures the rising edge
  sConfig.ICSelection = TIM_ICSELECTION_DIRECTTI; // Channel 2 uses the direct input, wired to the TIM1_CH2 GPIO pin
  if (HAL_TIM_IC_ConfigChannel(&htim1, &sConfig, TIM_CHANNEL_2) != HAL_OK)
  {
    /* Configuration Error */
    Error_Handler(__FILE__, __LINE__);
  }
  /*##-3- Configure the slave mode ###########################################*/
  /* Select the slave Mode: Reset Mode */
  sSlaveConfig.SlaveMode = TIM_SLAVEMODE_RESET; // Reset mode: the counter (CNT) is cleared and restarts on each trigger
  sSlaveConfig.InputTrigger = TIM_TS_TI2FP2;    // TI2FP2 (filtered channel-2 input) as trigger: the counter resets on each channel-2 rising edge
  if (HAL_TIM_SlaveConfigSynchronization(&htim1, &sSlaveConfig) != HAL_OK)
  {
    /* Configuration Error */
    Error_Handler(__FILE__, __LINE__);
  }
  __HAL_TIM_URS_ENABLE(&htim1);
}

void enableTim1CaptureCompareInterrupt(void)
{
  tim1_mode = TIM1_MODE_CAP_MEAS;
  tim1_ovf_cnt = 0U;
  get_freq_flag = 0U;

  /*##-4- Start the Input Capture in interrupt mode ##########################*/
  if (HAL_TIM_IC_Start_IT(&htim1, TIM_CHANNEL_2) != HAL_OK) // Start channel-2 input capture in interrupt mode
  {
    /* Starting Error */
    Error_Handler(__FILE__, __LINE__);
  }

  /*##-5- Start the Input Capture in interrupt mode ##########################*/
  if (HAL_TIM_IC_Start_IT(&htim1, TIM_CHANNEL_1) != HAL_OK)
  {
    /* Starting Error */
    Error_Handler(__FILE__, __LINE__);
  }
  /*##-6- Enable the TIM1 global Interrupt ####################################*/
  HAL_NVIC_SetPriority(TIM1_CC_IRQn, 0, 1);
  HAL_NVIC_EnableIRQ(TIM1_CC_IRQn);

  // Key: enable the update interrupt for overflow counting
  __HAL_TIM_ENABLE_IT(&htim1, TIM_IT_UPDATE);
}

void disableTim1CaptureCompareInterrupt(void)
{
  /*##-7- Disable the TIM1 global Interrupt ####################################*/
  HAL_NVIC_DisableIRQ(TIM1_CC_IRQn);
  __HAL_TIM_DISABLE_IT(&htim1, TIM_IT_UPDATE);
  tim1_mode = TIM1_MODE_IDLE;
  tim1_ovf_cnt = 0U;
  /*##-8- Stop the Input Capture in interrupt mode ##########################*/
  if (HAL_TIM_IC_Stop_IT(&htim1, TIM_CHANNEL_2) != HAL_OK)
  {
    /* Stopping Error */
    Error_Handler(__FILE__, __LINE__);
  }

  /*##-9- Stop the Input Capture in interrupt mode ##########################*/
  if (HAL_TIM_IC_Stop_IT(&htim1, TIM_CHANNEL_1) != HAL_OK)
  {
    /* Stopping Error */
    Error_Handler(__FILE__, __LINE__);
  }
}

void enableTim1PWMOutput(void)
{
  tim1_mode = TIM1_MODE_PWM_BURST;
  HAL_TIMEx_PWMN_Start(&htim1, TIM_CHANNEL_3);
  if (HAL_TIM_Base_Start_IT(&htim1) != HAL_OK)
  {
    Error_Handler(__FILE__, __LINE__);
  }
}
void disableTim1PWMOutput(void)
{
  HAL_TIMEx_PWMN_Stop(&htim1, TIM_CHANNEL_3);
  if (HAL_TIM_Base_Stop_IT(&htim1) != HAL_OK)
  {
    Error_Handler(__FILE__, __LINE__);
  }
  tim1_mode = TIM1_MODE_IDLE;
}
void enableTim2PWMOutput(void)
{
  if (HAL_TIM_PWM_Start(&htim2, TIM_CHANNEL_4) != HAL_OK)
  {
    Error_Handler(__FILE__, __LINE__);
  }
  if (HAL_TIM_Base_Start_IT(&htim2) != HAL_OK)
  {
    Error_Handler(__FILE__, __LINE__);
  }
}
void disableTim2PWMOutput(void)
{
  if (HAL_TIM_PWM_Stop(&htim2, TIM_CHANNEL_4) != HAL_OK)
  {
    Error_Handler(__FILE__, __LINE__);
  }
  if (HAL_TIM_Base_Stop_IT(&htim2) != HAL_OK)
  {
    Error_Handler(__FILE__, __LINE__);
  }
}
void app_delay(uint32_t delay_ms)
{
  if (osKernelGetState() != osKernelRunning)
  {
    HAL_Delay(delay_ms);
  }
  else
  {
    osDelay(delay_ms);
  }
}

void TIM2_PWM_Init(uint16_t arr, uint16_t psc, uint16_t pulse)
{
  /* USER CODE BEGIN TIM2_Init 0 */

  /* USER CODE END TIM2_Init 0 */

  TIM_ClockConfigTypeDef sClockSourceConfig = {0};
  TIM_MasterConfigTypeDef sMasterConfig = {0};
  TIM_OC_InitTypeDef sConfigOC = {0};

  /* USER CODE BEGIN TIM2_Init 1 */

  /* USER CODE END TIM2_Init 1 */
  htim2.Instance = TIM2;
  htim2.Init.Prescaler = psc - 1;
  htim2.Init.CounterMode = TIM_COUNTERMODE_UP;
  htim2.Init.Period = arr - 1;
  htim2.Init.ClockDivision = TIM_CLOCKDIVISION_DIV1;
  htim2.Init.RepetitionCounter = 0;
  htim2.Init.AutoReloadPreload = TIM_AUTORELOAD_PRELOAD_DISABLE;
  if (HAL_TIM_Base_Init(&htim2) != HAL_OK)
  {
    Error_Handler(__FILE__, __LINE__);
  }
  /* When the APB1 bus clock has to be lowered (prescaler > 1), the timer clock is automatically multiplied by 2. */
  sClockSourceConfig.ClockSource = TIM_CLOCKSOURCE_INTERNAL; // APB2 Bus Clock 84MHZ×2=168MHZ
  if (HAL_TIM_ConfigClockSource(&htim2, &sClockSourceConfig) != HAL_OK)
  {
    Error_Handler(__FILE__, __LINE__);
  }
  if (HAL_TIM_PWM_Init(&htim2) != HAL_OK)
  {
    Error_Handler(__FILE__, __LINE__);
  }
  sMasterConfig.MasterOutputTrigger = TIM_TRGO_RESET;
  sMasterConfig.MasterSlaveMode = TIM_MASTERSLAVEMODE_DISABLE;
  if (HAL_TIMEx_MasterConfigSynchronization(&htim2, &sMasterConfig) != HAL_OK)
  {
    Error_Handler(__FILE__, __LINE__);
  }
  sConfigOC.OCMode = TIM_OCMODE_PWM1;
  sConfigOC.Pulse = pulse;
  sConfigOC.OCPolarity = TIM_OCPOLARITY_HIGH;
  sConfigOC.OCNPolarity = TIM_OCNPOLARITY_HIGH;
  sConfigOC.OCFastMode = TIM_OCFAST_DISABLE;
  sConfigOC.OCIdleState = TIM_OCIDLESTATE_RESET;
  sConfigOC.OCNIdleState = TIM_OCNIDLESTATE_RESET;

  if (HAL_TIM_PWM_ConfigChannel(&htim2, &sConfigOC, TIM_CHANNEL_4) != HAL_OK)
  {
    Error_Handler(__FILE__, __LINE__);
  }
  /* TIM2 is a general-purpose timer: no complementary output / dead-time config */
  /* USER CODE BEGIN TIM2_Init 2 */

  /* USER CODE END TIM2_Init 2 */
  HAL_TIM_MspPostInit(&htim2);

  __HAL_TIM_SET_COMPARE(&htim2, TIM_CHANNEL_4, pulse);
}
/**
 * @brief  TIM1 PWM Initialization (Channel 4, PE14 Pin)
 * @param  arr: Auto-reload value (determines PWM period)
 * @param  psc: Prescaler (determines the timer clock frequency)
 * @param  pulse: Pulse value (determines PWM duty cycle)
 * @retval None
 * arr, psc: f = 168MHz / ((arr+1) * (psc+1)), max usable ~28 MHz, e.g. TIM1_PWM_Init(2,3) with compare value 1: __HAL_TIM_SET_COMPARE(&htim1, LED_PWM_IN_CHANNEL, 1);
 */
void TIM1_PWM_Init(uint16_t arr, uint16_t psc, uint16_t pulse)
{
  /* USER CODE BEGIN TIM1_Init 0 */

  /* USER CODE END TIM1_Init 0 */

  TIM_ClockConfigTypeDef sClockSourceConfig = {0};
  TIM_MasterConfigTypeDef sMasterConfig = {0};
  TIM_OC_InitTypeDef sConfigOC = {0};
  TIM_BreakDeadTimeConfigTypeDef sBreakDeadTimeConfig = {0};

  /* USER CODE BEGIN TIM1_Init 1 */

  /* USER CODE END TIM1_Init 1 */
  htim1.Instance = TIM1;
  htim1.Init.Prescaler = psc - 1;
  htim1.Init.CounterMode = TIM_COUNTERMODE_UP;
  htim1.Init.Period = arr - 1;
  htim1.Init.ClockDivision = TIM_CLOCKDIVISION_DIV1;
  htim1.Init.RepetitionCounter = 0;
  htim1.Init.AutoReloadPreload = TIM_AUTORELOAD_PRELOAD_DISABLE;
  if (HAL_TIM_Base_Init(&htim1) != HAL_OK)
  {
    Error_Handler(__FILE__, __LINE__);
  }
  /* When the APB1 bus clock has to be lowered (prescaler > 1), the timer clock is automatically multiplied by 2. */
  sClockSourceConfig.ClockSource = TIM_CLOCKSOURCE_INTERNAL; // APB2 Bus Clock 84MHZ×2=168MHZ
  if (HAL_TIM_ConfigClockSource(&htim1, &sClockSourceConfig) != HAL_OK)
  {
    Error_Handler(__FILE__, __LINE__);
  }
  if (HAL_TIM_PWM_Init(&htim1) != HAL_OK)
  {
    Error_Handler(__FILE__, __LINE__);
  }
  sMasterConfig.MasterOutputTrigger = TIM_TRGO_RESET;
  sMasterConfig.MasterSlaveMode = TIM_MASTERSLAVEMODE_DISABLE;
  if (HAL_TIMEx_MasterConfigSynchronization(&htim1, &sMasterConfig) != HAL_OK)
  {
    Error_Handler(__FILE__, __LINE__);
  }
  sConfigOC.OCMode = TIM_OCMODE_PWM1;
  sConfigOC.Pulse = pulse;
  sConfigOC.OCPolarity = TIM_OCPOLARITY_HIGH;
  sConfigOC.OCNPolarity = TIM_OCNPOLARITY_HIGH;
  sConfigOC.OCFastMode = TIM_OCFAST_DISABLE;
  sConfigOC.OCIdleState = TIM_OCIDLESTATE_RESET;
  sConfigOC.OCNIdleState = TIM_OCNIDLESTATE_RESET;

  if (HAL_TIM_PWM_ConfigChannel(&htim1, &sConfigOC, TIM_CHANNEL_3) != HAL_OK)
  {
    Error_Handler(__FILE__, __LINE__);
  }
  sBreakDeadTimeConfig.OffStateRunMode = TIM_OSSR_DISABLE;
  sBreakDeadTimeConfig.OffStateIDLEMode = TIM_OSSI_DISABLE;
  sBreakDeadTimeConfig.LockLevel = TIM_LOCKLEVEL_OFF;
  sBreakDeadTimeConfig.DeadTime = 0;
  sBreakDeadTimeConfig.BreakState = TIM_BREAK_DISABLE;
  sBreakDeadTimeConfig.BreakPolarity = TIM_BREAKPOLARITY_HIGH;
  sBreakDeadTimeConfig.AutomaticOutput = TIM_AUTOMATICOUTPUT_DISABLE;
  if (HAL_TIMEx_ConfigBreakDeadTime(&htim1, &sBreakDeadTimeConfig) != HAL_OK)
  {
    Error_Handler(__FILE__, __LINE__);
  }
  /* USER CODE BEGIN TIM1_Init 2 */

  /* USER CODE END TIM1_Init 2 */
  HAL_TIM_MspPostInit(&htim1);

  __HAL_TIM_SET_COMPARE(&htim1, TIM_CHANNEL_3, pulse);
}

void HAL_TIM_Base_MspInit(TIM_HandleTypeDef *tim_baseHandle)
{

  if (tim_baseHandle->Instance == TIM1)
  {
    /* 1. Enable clocks */
    __HAL_RCC_TIM1_CLK_ENABLE();
    __HAL_RCC_GPIOE_CLK_ENABLE();

    /* 2. Configure PE11 (TIM1_CH2) as alternate function for pulse counting */
    GPIO_InitTypeDef GPIO_InitStruct = {0};
    GPIO_InitStruct.Pin = GPIO_PIN_11;
    GPIO_InitStruct.Mode = GPIO_MODE_AF_PP;
    GPIO_InitStruct.Pull = GPIO_PULLUP;
    GPIO_InitStruct.Speed = GPIO_SPEED_HIGH;
    GPIO_InitStruct.Alternate = GPIO_AF1_TIM1;
    HAL_GPIO_Init(GPIOE, &GPIO_InitStruct);

    /* 3. Configure NVIC (for overflow counting in gate mode) */
    HAL_NVIC_SetPriority(TIM1_UP_TIM10_IRQn, 0, 0);
    HAL_NVIC_EnableIRQ(TIM1_UP_TIM10_IRQn);
  }
  if (tim_baseHandle->Instance == TIM2)
  {
    __HAL_RCC_TIM2_CLK_ENABLE();
  }
}
void HAL_TIM_PWM_MspInit(TIM_HandleTypeDef *tim_pwmHandle)
{

  if (tim_pwmHandle->Instance == TIM2)
  {
    /* USER CODE BEGIN TIM2_MspInit 0 */

    /* USER CODE END TIM2_MspInit 0 */
    /* TIM2 clock enable */
    __HAL_RCC_TIM2_CLK_ENABLE();
    /* USER CODE BEGIN TIM2_MspInit 1 */

    /* USER CODE END TIM2_MspInit 1 */
  }
  if (tim_pwmHandle->Instance == TIM1)
  {
    /* USER CODE BEGIN TIM1_MspInit 0 */
    __HAL_RCC_TIM1_CLK_ENABLE();
    /* USER CODE END TIM1_MspInit 0 */
  }
}
void HAL_TIM_Base_MspDeInit(TIM_HandleTypeDef *tim_baseHandle)
{

  if (tim_baseHandle->Instance == TIM1)
  {
    __HAL_RCC_TIM1_CLK_DISABLE();
  }
  if (tim_baseHandle->Instance == TIM2)
  {
    __HAL_RCC_TIM2_CLK_DISABLE();
  }
}

void HAL_TIM_MspPostInit(TIM_HandleTypeDef *timHandle)
{

  GPIO_InitTypeDef GPIO_InitStruct = {0};
  if (timHandle->Instance == TIM1)
  {
    /* USER CODE BEGIN TIM1_MspPostInit 0 */

    /* USER CODE END TIM1_MspPostInit 0 */
    __HAL_RCC_GPIOE_CLK_ENABLE();
    /**TIM1 GPIO Configuration
    PE12     ------> TIM1_CH3
    */
    GPIO_InitStruct.Pin = LED_PWM_IN;
    GPIO_InitStruct.Mode = GPIO_MODE_AF_PP;
    GPIO_InitStruct.Pull = GPIO_NOPULL;
    GPIO_InitStruct.Speed = GPIO_SPEED_FREQ_LOW;
    GPIO_InitStruct.Alternate = GPIO_AF1_TIM1;
    HAL_GPIO_Init(LED_PWM_IN_GPIO_Port, &GPIO_InitStruct);

    /* USER CODE BEGIN TIM1_MspPostInit 1 */

    /* USER CODE END TIM1_MspPostInit 1 */
  }
  if (timHandle->Instance == TIM2)
  {
    /* USER CODE BEGIN TIM2_MspPostInit 0 */

    /* USER CODE END TIM2_MspPostInit 0 */
    __HAL_RCC_GPIOA_CLK_ENABLE();
    /**TIM2 GPIO Configuration
    PA3     ------> TIM2_CH4
    */
    GPIO_InitStruct.Pin = PWM_BLASI;
    GPIO_InitStruct.Mode = GPIO_MODE_AF_PP;
    GPIO_InitStruct.Pull = GPIO_NOPULL;
    GPIO_InitStruct.Speed = GPIO_SPEED_FREQ_LOW;
    GPIO_InitStruct.Alternate = GPIO_AF1_TIM2;
    HAL_GPIO_Init(PWM_BLASI_GPIO_Port, &GPIO_InitStruct);

    /* USER CODE BEGIN TIM2_MspPostInit 1 */

    /* USER CODE END TIM2_MspPostInit 1 */
  }
}

/**
 * @brief  Generate a fixed number of PWM pulses using the TIM1 repetition counter
 * @param  num_pulses: number of pulses to generate
 * @retval None
 */
void TIM1_Generate_N_Pulses(uint16_t num_pulses)
{
  if (num_pulses == 0)
  {
    return;
  }
  /* Enable the TIM1 update interrupt */
  HAL_NVIC_SetPriority(TIM1_UP_TIM10_IRQn, 0, 0);
  HAL_NVIC_EnableIRQ(TIM1_UP_TIM10_IRQn);
  /* Set the repetition counter. The hardware raises the interrupt after (num_pulses) update events */
  /* Note: the RepetitionCounter register must be loaded with N-1 to get N pulses */
  // 1. Set the repetition counter value
  htim1.Instance->RCR = num_pulses - 1;

  // 2. Key step: manually generate an update event
  //    This forces the RCR value into the active repetition counter,
  //    and also clears CNT so counting starts from 0.
  HAL_TIM_GenerateEvent(&htim1, TIM_EVENTSOURCE_UPDATE);

  // 3. Clear the update interrupt flag
  //    The manual update event above leaves the flag set; if not cleared,
  //    the ISR fires immediately and breaks the pulse count.
  __HAL_TIM_CLEAR_IT(&htim1, TIM_IT_UPDATE);
}

/**
 * @brief  Timer period elapsed callback
 * @note   Entered when TIM1 completes the requested number of pulses
 * @param  htim : TIM handle
 * @retval None
 */

void HAL_TIM_PeriodElapsedCallback(TIM_HandleTypeDef *htim)
{
  /* USER CODE BEGIN Callback 0 */

  /* USER CODE END Callback 0 */

  /* USER CODE BEGIN Callback 1 */

  if (htim->Instance == TIM6)
  {
    HAL_IncTick();
    return;
  }

  // Check for the TIM1 update interrupt
  if (htim->Instance == TIM1)
  {
    if (tim1_mode == TIM1_MODE_CAP_MEAS)
    {
      // Capture-measurement mode: update events only count overflows
      tim1_ovf_cnt++;
      return;
    }
    if (tim1_mode == TIM1_MODE_PWM_BURST)
    {
      // Stop the PWM pulse output
      HAL_TIM_PWM_Stop_IT(&htim1, TIM_CHANNEL_3);
      HAL_TIM_Base_Stop_IT(&htim1);
      tim1_mode = TIM1_MODE_IDLE;
      return;
    }
  }
  /* USER CODE END Callback 1 */
}
static uint32_t TIM1_GetCaptureClockHz(void)
{
  RCC_ClkInitTypeDef clk = {0};
  uint32_t latency = 0;
  uint32_t pclk2 = HAL_RCC_GetPCLK2Freq();

  HAL_RCC_GetClockConfig(&clk, &latency);
  if (clk.APB2CLKDivider == RCC_HCLK_DIV1)
  {
    return pclk2;
  }
  return pclk2 * 2U;
}

/**
 * @brief Configure TIM1 in external clock mode (for high-frequency measurement)
 */
void TIM1_GateMode_Init(void)
{
  HAL_TIM_Base_DeInit(&htim1);

  htim1.Instance = TIM1;
  htim1.Init.Prescaler = 0;
  htim1.Init.CounterMode = TIM_COUNTERMODE_UP;
  htim1.Init.Period = 0xFFFF; // Must be 65535
  htim1.Init.ClockDivision = TIM_CLOCKDIVISION_DIV1;
  HAL_TIM_Base_Init(&htim1);

  // External clock mode 1: counting pulses supplied by PE11 (TIM1_CH2)
  TIM_SlaveConfigTypeDef sSlaveConfig = {0};
  sSlaveConfig.SlaveMode = TIM_SLAVEMODE_EXTERNAL1;
  sSlaveConfig.InputTrigger = TIM_TS_TI2FP2;
  sSlaveConfig.TriggerPolarity = TIM_TRIGGERPOLARITY_RISING;
  sSlaveConfig.TriggerFilter = 0;
  HAL_TIM_SlaveConfigSynchronization(&htim1, &sSlaveConfig);

  tim1_mode = TIM1_MODE_CAP_MEAS;
  tim1_ovf_cnt = 0;

  // Enable the overflow interrupt handling
  HAL_NVIC_SetPriority(TIM1_UP_TIM10_IRQn, 0, 0);
  HAL_NVIC_EnableIRQ(TIM1_UP_TIM10_IRQn);

  __HAL_TIM_URS_ENABLE(&htim1);
  __HAL_TIM_ENABLE_IT(&htim1, TIM_IT_UPDATE);
}
/**
 * @brief Frequency counting over a measured CPU-cycle interval; restores TIM1.
 * @return 0: success, -1: timeout
 */
int Measure_Frequency_Gated(void)
{
  __HAL_RCC_TIM1_CLK_ENABLE();
  __HAL_RCC_GPIOE_CLK_ENABLE();
  GPIO_InitTypeDef input = {0};
  input.Pin = GPIO_PIN_11;
  input.Mode = GPIO_MODE_AF_PP;
  input.Pull = GPIO_PULLUP;
  input.Speed = GPIO_SPEED_FREQ_HIGH;
  input.Alternate = GPIO_AF1_TIM1;
  HAL_GPIO_Init(GPIOE, &input);
  uint32_t primask = __get_PRIMASK();
  printf("FREQ_DIAG: PE11 configured; PRIMASK=%lu BASEPRI=%lu IPSR=%lu\r\n",
         (unsigned long)primask, (unsigned long)__get_BASEPRI(), (unsigned long)__get_IPSR());
  __disable_irq();
  /* The update ISR uses HAL_TIM_IRQHandler(&htim1), even when no PWM
   * command has initialized the HAL handle since power-on. */
  htim1.Instance = TIM1;
  uint32_t cr1 = TIM1->CR1, cr2 = TIM1->CR2, smcr = TIM1->SMCR;
  uint32_t dier = TIM1->DIER, ccer = TIM1->CCER, bdtr = TIM1->BDTR;
  uint32_t ccmr1 = TIM1->CCMR1, psc = TIM1->PSC, arr = TIM1->ARR;
  uint32_t rcr = TIM1->RCR, cnt = TIM1->CNT;
  uint8_t mode = tim1_mode;
  uint32_t saved_ovf = tim1_ovf_cnt;
  uint32_t irq_enabled = NVIC_GetEnableIRQ(TIM1_UP_TIM10_IRQn);
  uint32_t irq_priority = NVIC_GetPriority(TIM1_UP_TIM10_IRQn);
  uint32_t cc_enabled = NVIC_GetEnableIRQ(TIM1_CC_IRQn);
  uint32_t cc_priority = NVIC_GetPriority(TIM1_CC_IRQn);
  uint32_t ccr1 = TIM1->CCR1, ccr2 = TIM1->CCR2;
  TIM1->CR1 = 0;
  TIM1->DIER = 0;
  TIM1->CCER = 0;
  TIM1->BDTR = 0;
  TIM1->CR2 = 0;
  TIM1->PSC = 0;
  TIM1->ARR = 0xFFFF;
  TIM1->RCR = 0;
  TIM1->CCMR1 = TIM_CCMR1_CC2S_0;
  TIM1->SMCR = TIM_TS_TI2FP2 | TIM_SLAVEMODE_EXTERNAL1;
  TIM1->CR1 = TIM_CR1_URS;
  TIM1->EGR = TIM_EGR_UG;
  TIM1->SR = 0;
  TIM1->CNT = 0;
  tim1_ovf_cnt = 0;
  tim1_mode = TIM1_MODE_CAP_MEAS;
  uwFrequency = 0;
  measured_frequency_hz = 0.0f;
  measured_duty_percent = NAN;
  measured_duty_status = 2;
  duty_count = 0;
  duty_error = 0;
  get_freq_flag = 0;
  NVIC_SetPriority(TIM1_UP_TIM10_IRQn, 0);
  NVIC_EnableIRQ(TIM1_UP_TIM10_IRQn);
  TIM1->DIER = TIM_DIER_UIE;
  CoreDebug->DEMCR |= CoreDebug_DEMCR_TRCENA_Msk;
  DWT->CTRL |= DWT_CTRL_CYCCNTENA_Msk;
  uint32_t start = DWT->CYCCNT;
  uint32_t start_ms = HAL_GetTick();
  TIM1->CR1 |= TIM_CR1_CEN;
  __set_PRIMASK(primask);

  // Emit this marker only after restoring the interrupt mask. Elapsed cycles
  // below include the short UART transmission as well as the original wait.
  printf("FREQ_DIAG: gate armed CR1=%lx SMCR=%lx CNT=%lu; waiting for tick\r\n",
         (unsigned long)TIM1->CR1, (unsigned long)TIM1->SMCR, (unsigned long)TIM1->CNT);
  app_delay(1000);

  __disable_irq();
  TIM1->CR1 &= ~TIM_CR1_CEN;
  uint32_t elapsed = DWT->CYCCNT - start;
  uint32_t elapsed_ms = HAL_GetTick() - start_ms;
  uint32_t raw_count = TIM1->CNT;
  uint32_t end_status = TIM1->SR;
  uint32_t overflows = tim1_ovf_cnt;
  if (TIM1->SR & TIM_SR_UIF)
    overflows++;
  uint64_t pulses = (uint64_t)overflows * 65536ULL + TIM1->CNT;
  TIM1->DIER = 0;
  TIM1->SR = 0;
  __set_PRIMASK(primask);
  printf("FREQ_DIAG: gate done count=%lu ovf=%lu PE11=%u\r\n",
         (unsigned long)raw_count, (unsigned long)overflows,
         (unsigned)((GPIOE->IDR & GPIO_PIN_11) != 0U));
  __disable_irq();
  if (elapsed && pulses)
  {
    measured_frequency_hz = (float)((double)pulses * SystemCoreClock / elapsed);
    measured_duty_status = 1;
    if (measured_frequency_hz >= 10.0f && measured_frequency_hz <= 20000.0f)
    {
      uint32_t clock = TIM1_GetCaptureClockHz();
      uint32_t divisor = (uint32_t)ceilf(clock / (measured_frequency_hz * 40000.0f));
      if (divisor < 1) divisor = 1;
      TIM1->SMCR = 0;
      TIM1->PSC = divisor - 1;
      TIM1->CCMR1 = TIM_CCMR1_CC1S_1 | TIM_CCMR1_CC2S_0;
      TIM1->CCER = TIM_CCER_CC1E | TIM_CCER_CC1P | TIM_CCER_CC2E;
      TIM1->EGR = TIM_EGR_UG;
      TIM1->CNT = 0;
      TIM1->SR = 0;
      tim1_ovf_cnt = 0;
      duty_count = duty_error = duty_have_rise = duty_have_fall = 0;
      duty_discard = 2;
      duty_active = 1;
      NVIC_SetPriority(TIM1_CC_IRQn, 0);
      NVIC_ClearPendingIRQ(TIM1_CC_IRQn);
      NVIC_EnableIRQ(TIM1_CC_IRQn);
      TIM1->DIER = TIM_DIER_UIE | TIM_DIER_CC1IE | TIM_DIER_CC2IE;
      TIM1->CR1 |= TIM_CR1_CEN;
      __set_PRIMASK(primask);
      uint32_t deadline = HAL_GetTick();
      while (!duty_error && duty_count < DUTY_SAMPLE_COUNT && HAL_GetTick() - deadline < 2200U)
        app_delay(1);
      __disable_irq();
      TIM1->CR1 &= ~TIM_CR1_CEN;
      TIM1->DIER = 0;
      duty_active = 0;
      measured_duty_status = duty_error ? 3 : 2;
      if (!duty_error && duty_count == DUTY_SAMPLE_COUNT)
      {
        uint64_t total_period = 0, total_high = 0;
        float expected = clock / (divisor * measured_frequency_hz);
        uint8_t stable = 1;
        for (uint8_t i = 0; i < DUTY_SAMPLE_COUNT; i++)
        {
          if (fabsf(duty_period[i] - expected) > expected * 0.15f)
            stable = 0;
          total_period += duty_period[i];
          total_high += duty_high[i];
        }
        measured_duty_status = stable ? 0 : 3;
        if (stable)
          measured_duty_percent = (float)(100.0 * total_high / total_period);
      }
    }
  }
  TIM1->SR = 0;
  TIM1->CR1 = cr1 & ~TIM_CR1_CEN;
  TIM1->CR2 = cr2;
  TIM1->SMCR = smcr;
  TIM1->CCMR1 = ccmr1;
  TIM1->PSC = psc;
  TIM1->ARR = arr;
  TIM1->RCR = rcr;
  TIM1->CCR1 = ccr1;
  TIM1->CCR2 = ccr2;
  TIM1->EGR = TIM_EGR_UG;
  TIM1->SR = 0;
  TIM1->CNT = cnt;
  TIM1->CCER = ccer;
  TIM1->BDTR = bdtr;
  tim1_mode = mode;
  tim1_ovf_cnt = saved_ovf;
  NVIC_ClearPendingIRQ(TIM1_UP_TIM10_IRQn);
  NVIC_SetPriority(TIM1_UP_TIM10_IRQn, irq_priority);
  if (!irq_enabled)
    NVIC_DisableIRQ(TIM1_UP_TIM10_IRQn);
  NVIC_ClearPendingIRQ(TIM1_CC_IRQn);
  NVIC_SetPriority(TIM1_CC_IRQn, cc_priority);
  if (!cc_enabled) NVIC_DisableIRQ(TIM1_CC_IRQn);
  TIM1->DIER = dier;
  TIM1->CR1 = cr1;
  __set_PRIMASK(primask);

  printf("FREQ_DIAG: count=%lu ovf=%lu sr=0x%08lx pulses=%llu cycles=%lu core=%lu tick_ms=%lu gate_ms=%.3f hz=%.3f\r\n",
         (unsigned long)raw_count, (unsigned long)overflows, (unsigned long)end_status,
         (unsigned long long)pulses, (unsigned long)elapsed, (unsigned long)SystemCoreClock,
         (unsigned long)elapsed_ms, (double)elapsed * 1000.0 / SystemCoreClock,
         (double)measured_frequency_hz);
  uwDutyCycle = 0;
  printf("DUTY_DIAG: status=%u samples=%u error=%u duty=%.4f%%\r\n",
         measured_duty_status, duty_count, duty_error, (double)measured_duty_percent);
  if (measured_duty_status == 0)
    uwDutyCycle = (uint32_t)(measured_duty_percent + 0.5f);
  if (elapsed == 0 || pulses == 0)
    return -1;
  uwFrequency = (uint32_t)((pulses * SystemCoreClock + elapsed / 2) / elapsed);
  get_freq_flag = 1;
  return 0;
}
#if 1
/**
 * @brief  Input Capture callback in non blocking mode
 * @param  htim: TIM IC handle
 * @retval None
 */
/* ANCHOR - TIM1 input capture interrupt callback */
/* Records data only; no computation here */
void HAL_TIM_IC_CaptureCallback(TIM_HandleTypeDef *htim)
{
  if (htim->Instance != TIM1 || tim1_mode != TIM1_MODE_CAP_MEAS)
    return;

  uint32_t current_ovf = tim1_ovf_cnt;

  /* --- Channel 1: falling edge (pulse width) --- */
  if (htim->Channel == HAL_TIM_ACTIVE_CHANNEL_1)
  {
    last_ccr1 = htim->Instance->CCR1;
    last_ccr1_ovf = current_ovf;
    last_ccr1_valid = 1U;
  }

  /* --- Channel 2: rising edge (period start / reset) --- */
  if (htim->Channel == HAL_TIM_ACTIVE_CHANNEL_2)
  {
    uint32_t ccr2 = htim->Instance->CCR2;
    uint32_t ovf2 = current_ovf; // Overflow count as of just before the reset
    tim1_ovf_cnt = 0U;           // Reset the software overflow counter

    // A sample is complete only if the falling edge (CC1) was caught this period
    if (last_ccr1_valid && raw_sample_idx < MAX_SAMPLES)
    {
      capture_buffer[raw_sample_idx].cc1 = last_ccr1;
      capture_buffer[raw_sample_idx].ovf1 = last_ccr1_ovf;
      capture_buffer[raw_sample_idx].cc2 = ccr2;
      capture_buffer[raw_sample_idx].ovf2 = ovf2;
      // printf("Captured Sample %u: CCR1 = %lu (Ovf: %lu), CCR2 = %lu (Ovf: %lu)\r\n",
      // raw_sample_idx, last_ccr1, last_ccr1_ovf, ccr2, ovf2);
      raw_sample_idx++;
      last_ccr1_valid = 0U;

      if (raw_sample_idx >= MAX_SAMPLES)
      {
        get_freq_flag = 1;                    // Sample buffer full
        disableTim1CaptureCompareInterrupt(); // Stop interrupts to protect the data
      }
    }
  }
}
#endif
/**
 * @brief Called at task level: process the raw samples in the buffer and update the results
 */
void TIM1_Calculate_Results(void)
{
  if (get_freq_flag == 0)
    return;

  uint64_t sum_freq = 0;
  uint64_t sum_duty = 0;
  uint32_t valid_count = 0;
  uint32_t duty_valid_count = 0;

  uint32_t tim_clk = TIM1_GetCaptureClockHz();
  uint32_t cnt_clk = tim_clk / (htim1.Init.Prescaler + 1U);
  uint64_t arrp1 = (uint64_t)htim1.Init.Period + 1ULL;
  // printf("Timer Clock = %lu Hz, Count Clock = %lu Hz\r\n", tim_clk, cnt_clk);
  for (uint8_t i = 2; i < raw_sample_idx; i++)
  {
    // 1. Compute the period in timer ticks
    uint64_t period_ticks = (uint64_t)capture_buffer[i].cc2 + (uint64_t)capture_buffer[i].ovf2 * arrp1;
    if (period_ticks == 0)
      continue;
    // printf("arr1 = %lu, ovf1 = %lu, arr2 = %lu, ovf2 = %lu\r\n",
    // capture_buffer[i].cc1, capture_buffer[i].ovf1,
    // capture_buffer[i].cc2, capture_buffer[i].ovf2);
    // printf("Sample %u: Period Ticks = %lu\r\n", i, period_ticks);
    //  2. Compute the high-level time in ticks
    uint64_t high_ticks = (uint64_t)capture_buffer[i].cc1 + (uint64_t)capture_buffer[i].ovf1 * arrp1;
    if (high_ticks > period_ticks)
      high_ticks = period_ticks;

    // 3. Compute frequency and duty cycle
    uint32_t f = (uint32_t)((uint64_t)cnt_clk / period_ticks);
    uint32_t d = (uint32_t)((high_ticks * 100ULL + (period_ticks / 2)) / period_ticks);
    // printf("Sample %u: Freq = %lu Hz, Duty = %lu%%\r\n", i, f, d);
    sum_freq += f;
    if (f < DUTY_MEASURE_MAX_HZ)
    {
      sum_duty += d;
      duty_valid_count++;
    }
    valid_count++;
  }

  if (valid_count > 0)
  {
    uwFrequency = (uint32_t)(sum_freq / valid_count);
    if (uwFrequency >= DUTY_MEASURE_MAX_HZ || duty_valid_count == 0U)
    {
      uwDutyCycle = 0U;
    }
    else
    {
      uwDutyCycle = (uint32_t)(sum_duty / duty_valid_count);
    }
  }

  // Reset the sampling state for the next acquisition
  raw_sample_idx = 0;
}
/**
 * @brief TIM MSP Initialization
 *        This function configures the hardware resources used in this example:
 *           - Peripheral's clock enable
 *           - Peripheral's GPIO Configuration
 * @param htim: TIM handle pointer
 * @retval None
 */
void HAL_TIM_IC_MspInit(TIM_HandleTypeDef *htim)
{
  GPIO_InitTypeDef GPIO_InitStruct;

  /*##-1- Enable peripherals and GPIO Clocks #################################*/
  /* TIMx Peripheral clock enable */
  __HAL_RCC_TIM1_CLK_ENABLE();

  /* Enable GPIO channels Clock */
  __HAL_RCC_GPIOE_CLK_ENABLE();

  /* Configure  (TIMx_Channel) in Alternate function, push-pull and 100MHz speed */
  GPIO_InitStruct.Pin = GPIO_PIN_11;
  GPIO_InitStruct.Mode = GPIO_MODE_AF_PP;
  GPIO_InitStruct.Pull = GPIO_PULLUP;
  GPIO_InitStruct.Speed = GPIO_SPEED_HIGH;
  GPIO_InitStruct.Alternate = GPIO_AF1_TIM1;
  HAL_GPIO_Init(GPIOE, &GPIO_InitStruct);

  /*##-2- Configure the NVIC for TIMx #########################################*/
  /* Sets the priority grouping field */
  HAL_NVIC_SetPriority(TIM1_CC_IRQn, 0, 1);

  /* Enable the TIM1 global Interrupt */
  HAL_NVIC_EnableIRQ(TIM1_CC_IRQn);
}

//
// Created by xuebin on 24-8-26.
//

#include "widget_main.h"
#include <stdio.h>
#include "bsp.h"
#include "bsp_in_flash.h"
#include "bsp_log.h"
#include "cmsis_os2.h"
#include "lv_port_disp_template.h"
#include "widget_func.h"

extern osMutexId_t show_mutexHandle;
extern lv_obj_t *page1;
extern lv_obj_t *page2;
extern lv_obj_t *page3;
extern lv_obj_t *rotate_page1;
extern lv_obj_t *rotate_page3;

osThreadId_t widget_main_flush_task_handle;
const osThreadAttr_t widget_main_flush_task_attributes = {
	.name = "widget_main_flush_task_handle",
	.stack_size = 1024 * 8,
	.priority = (osPriority_t)osPriorityNormal,
};

open_machine_group_t open_machine_group;
lcd_protocol_label_group_t lcd_protocol_group;
lcd_protocol_label_group_t lcd_protocol_group_rotate;
lcd_protocol_label_group_t lcd_protocol_group_page3;
lcd_protocol_label_group_t lcd_protocol_group_page3_rotate;
sample_data_label_group_t sample_data_group;
sample_data_label_group_t sample_data_group_roate;
sample_data_page3_label_group_t sample_data_group_page3;
sample_data_page3_label_group_t sample_data_group_page3_roate;
fw_version_label_group_t fw_version_group;
// lcd_show_t lcd_show;
lcd_show_t lcd_show_page3;

__IO uint8_t current_page = 0;
__IO uint8_t open_en = 0;

lv_timer_t *open_machine_task;
static lv_timer_t *update_data_task;

#define SHOW_MUTEX_TIMEOUT_TICKS 100U

extern lv_obj_t *act_scr;
lcd_show_t lcd_show = {
	.protocol = "MIPI-DSI",
	.speed_pclk = "320MHz",
	.speed_hs = "850Mbps",
	.speed_lp = "10Mbps",
	.state = "RUNNING",
	.current = {0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0},
	.voltage = {0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0},
	.threshold = {0, 0, 0, 0, 0, 0, 0, 0},
	.version = {0x01020300, 0x01020301, 0x01020302, 0x01020303, 0x01020304, 0x01020305, 0x01020306, 0x01020307, 0x01020308},
	.ipv4 = "0.0.0.0"};
void widget_main_create(void)
{
	ui_open_machine(&open_machine_group);
	ui_main_init(&lcd_show, &lcd_protocol_group, &sample_data_group);
	ui_main_rotate_init(&lcd_show, &lcd_protocol_group_rotate, &sample_data_group_roate);
	ui_page3_init(&lcd_show_page3, &lcd_protocol_group_page3, &sample_data_group_page3);
	ui_page3_rotate_init(&lcd_show_page3, &lcd_protocol_group_page3_rotate, &sample_data_group_page3_roate);
	ui_sub_init(&fw_version_group);
	// lcd_show.version[0] = {0xff,0xff,0xff,0xff};
	uint32_t boot_version = 0;
	mem_read(0x0801FD7D, &boot_version, 1);
	const uint32_t cpu_sn_0 = *(__IO uint32_t *)(0x1FFF7A10);
	lcd_show.version[0] = boot_version;
	lcd_show.version[1] = sw_version[0] << 24 | sw_version[1] << 16 | sw_version[2] << 8 | sw_version[3];
	lcd_show.version[2] = 0xf1f2f3f4;
	lcd_show.version[3] = 0xf1f2f3f4;
	lcd_show.version[4] = cpu_sn_0;
	lcd_show.version[5] = 0xf1f2f3f4;
	current_page = PAGE_0;
}

void widget_flush_timer_cb(const lv_timer_t *timer)
{
	const lcd_show_t *show_buf = timer->user_data;
	if (open_en == 1)
	{
		if (lcd_show.firmware_page_requested) {
			lcd_show.firmware_page_requested = 0U;
			current_page = PAGE_2;
			lv_screen_load(page2);
		}
		lv_obj_t *active_screen = lv_screen_active();
		if (active_screen == page1)
		{
			ui_refresh_protocol(&lcd_protocol_group, show_buf);
			ui_refresh_sample_data(&sample_data_group, show_buf);
		}
		else if (active_screen == rotate_page1)
		{
			ui_refresh_protocol(&lcd_protocol_group_rotate, show_buf);
			ui_refresh_sample_data(&sample_data_group_roate, show_buf);
		}
		else if (active_screen == page3)
		{
			ui_refresh_protocol(&lcd_protocol_group_page3, show_buf);
			ui_refresh_sample_data_page3(&sample_data_group_page3, show_buf);
		}
		else if (active_screen == rotate_page3)
		{
			ui_refresh_protocol(&lcd_protocol_group_page3_rotate, show_buf);
			ui_refresh_sample_data_page3(&sample_data_group_page3_roate, show_buf);
		}
		else if (active_screen == page2)
		{
			ui_refresh_firmware_version(&fw_version_group, show_buf);
		}
	}
}

void open_machine_widget_jump(const lv_timer_t *timer)
{
	printf("open machine jump\r\n");
	open_en = 1;
	lv_timer_delete(open_machine_task);
	extern void ui_load_page_1();
	ui_load_page_1();
}

void lvgl_timer_task_entry(void *params)
{
	osDelay(1000);
	lv_init();
	lv_port_disp_init();
	printf("lvgl_timer_task_entry running\r\n");
	// Create the boot-screen jump timer

	open_machine_task = lv_timer_create((lv_timer_cb_t)open_machine_widget_jump, 3000, &lcd_show);
	lv_timer_enable(true);
	// lv_timer_ready(open_machine_task);
	// lv_timer_delete(update_data_task);

	// Create the page refresh timer
	update_data_task = lv_timer_create((lv_timer_cb_t)widget_flush_timer_cb, 100, &lcd_show);
	lv_timer_enable(true);
	lv_timer_ready(update_data_task);
	uint32_t last_tick = HAL_GetTick();
	while (1)
	{
		static uint32_t mutex_timeout_count = 0;
		const uint32_t now = HAL_GetTick();
		lv_tick_inc(now - last_tick);
		last_tick = now;
		if (osMutexAcquire(show_mutexHandle, SHOW_MUTEX_TIMEOUT_TICKS) == osOK)
		{
			lv_timer_handler();
			osMutexRelease(show_mutexHandle);
		}
		else
		{
			/* Do not let the LVGL task wait forever if another task loses the lock. */
			mutex_timeout_count++;
			if (mutex_timeout_count == 1U || (mutex_timeout_count % 100U) == 0U)
			{
				printf("LVGL show_mutex timeout, count=%lu\r\n",
				       (unsigned long)mutex_timeout_count);
			}
		}
		osDelay(10);
	}
}

void widget_main_task_init()
{
	widget_main_flush_task_handle = osThreadNew(lvgl_timer_task_entry, NULL, &widget_main_flush_task_attributes);
	if (widget_main_flush_task_handle == NULL)
	{
		// LOG_ERROR("widget init Error!");
	}
}

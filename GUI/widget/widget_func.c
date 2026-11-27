//
// Created by xuebin on 24-8-26.
//

#include "widget_func.h"

#include <math.h>
#include <stdio.h>
#include <string.h>

#include "bsp.h"
#include "bsp_channel_sel.h"
#include "cmsis_os2.h"
#include "lvgl.h"
#include "lcd.h"
LV_FONT_DECLARE(network_font_20);
LV_FONT_DECLARE(version_font);
static lv_obj_t *label_power_name[9];
static lv_obj_t *label_power_name_page3[3];
static const char *power_name[9] = {
    "    Name", "      vcc", "      iovcc", "      vsp", "      vsn",
    "      avdd", "      vdd", "      elvdd", "      elvss"};
static const char *power_name_page3[3] = {
    "    Name", "      elvdd", "      elvss"};

char *protocol_name[20] =
    {
        "MIPI_DPHY_VIDEO      ",
        "MIPI_DPHY_CMD        ",
        "MIPI_CPHY_VIDEO      ",
        "MIPI_CPHY_CMD        ",
        "SPI_3wire_9bit_I     ",
        "SPI_3wire_9bit_II    ",
        "SPI_4wire_8bit_I     ",
        "SPI_4wire_8bit_II    ",
        "MCU_8bit             ",
        "MCU_9bit             ",
        "MCU_16bit            ",
        "MCU_18bit            ",
        "MCU_24bit            ",
        "QSPI                 ",
        "RGB+SPI_3wire_9bit_I ",
        "RGB+SPI_3wire_9bit_II",
        "RGB+SPI_4wire_8bit_I ",
        "RGB+SPI_4wire_8bit_II",
        "RGB+SPI_SSD2828      ",
        "NULL                 ",
};

char *lcd_state[5] = {
    "Power Off",
    "Power On",
    "Sleep Out",
    "Display On",
    "Wait Key",
};

uint8_t fw_version_label[4][4] = {{0xff, 0xff, 0xff, 0xff}, {0xff, 0xff, 0xff, 0xff}, {0xff, 0xff, 0xff, 0xff}, {0xff, 0xff, 0xff, 0xff}};

// Use explicit values that match a 240x320 logical screen (fill width=240, height=320)
static lv_point_t line_h_points[] = {
    {0, 0},
    {0, 239},
};
static lv_point_t line_v_points[] = {
    {0, 0},
    {319, 0},
};

/* lv_line points are absolute coordinates and are not scaled by
 * lv_obj_set_size().  Keep the endpoints equal to the real table bounds. */
static const lv_point_precise_t table_h_landscape_points[] = {{0, 0}, {309, 0}};
static const lv_point_precise_t table_h_portrait_points[] = {{0, 0}, {234, 0}};
static const lv_point_precise_t table_v_main_points[] = {{0, 0}, {0, 180}};
static const lv_point_precise_t table_v_page3_points[] = {{0, 0}, {0, 60}};

const int label_height = 20;
const int x_line_0 = 5;
const int y_line_0 = 10;
const int data_step = 80;
const int x_line_1 = 5;
const int y_line_1 = 10 + label_height;
const int x_line_2 = 5;
const int y_line_2 = 10 + label_height * 2;
const int x_line_3 = 5;
const int y_line_3 = 10 + label_height * 3;
const int x_line_4 = 5;
const int y_line_4 = 10 + label_height * 4;
const int x_line_5 = 5;
const int y_line_5 = 10 + label_height * 5;
extern osMutexId_t show_mutexHandle;
static char network_ipv4_text[16] = "0.0.0.0";
static uint8_t network_display_state = 0U;

static void ui_style_power_table(lv_obj_t *page, sample_data_label_group_t *group)
{
    lv_obj_set_style_bg_color(page, lv_color_hex(0xF3F6FA), LV_PART_MAIN);
    lv_obj_set_style_text_color(page, lv_color_hex(0x243B53), LV_PART_MAIN);
    for (uint32_t i = 0; i < lv_obj_get_child_count(page); i++)
    {
        lv_obj_t *child = lv_obj_get_child(page, i);
        if (lv_obj_check_type(child, &lv_line_class))
            lv_obj_set_style_line_color(child, lv_color_hex(0xCBD5E1), LV_PART_MAIN);
    }
    for (int i = 0; i < 8; i++)
    {
        lv_obj_set_style_text_color(group->label_power_vol[i], lv_color_hex(0x1565C0), LV_PART_MAIN);
        lv_obj_set_style_text_color(group->label_power_cur[i], lv_color_hex(0x00796B), LV_PART_MAIN);
        lv_obj_set_style_text_color(group->label_power_th[i], lv_color_hex(0x64748B), LV_PART_MAIN);
        lv_obj_set_style_text_color(label_power_name[i + 1], lv_color_hex(0x17365D), LV_PART_MAIN);
        lv_obj_set_style_text_font(label_power_name[i + 1], &lv_font_montserrat_14, LV_PART_MAIN);
        lv_label_set_text(label_power_name[i + 1], power_name[i + 1] + 6);
        lv_obj_set_style_text_align(label_power_name[i + 1], LV_TEXT_ALIGN_CENTER, LV_PART_MAIN);
    }
}

lv_obj_t *page0 = NULL;
lv_obj_t *page1 = NULL;
lv_obj_t *page2 = NULL;
lv_obj_t *page3 = NULL;

lv_obj_t *rotate_page1 = NULL;
lv_obj_t *rotate_page2 = NULL;
lv_obj_t *rotate_page3 = NULL;

lv_obj_t *act_scr = NULL;

#define MAX_PAGE 3

void ui_init_style(lv_style_t *style)
{
    if (style->prop_cnt > 1)
        lv_style_reset(style);
    else
        lv_style_init(style);
}

void ui_label_init(lv_obj_t *label, const int32_t pos_x, const int32_t pos_y, const int32_t width, const int32_t height,
                   const char *text)
{
    lv_label_set_text(label, text);
    lv_label_set_long_mode(label, LV_LABEL_LONG_WRAP);
    lv_obj_set_pos(label, pos_x, pos_y);
    lv_obj_set_size(label, width, height);

    // Write style for first_screen_label_1, Part: LV_PART_MAIN, State: LV_STATE_DEFAULT.
    //  lv_obj_set_style_border_width(label, 0, LV_PART_MAIN|LV_STATE_DEFAULT);
    //  lv_obj_set_style_radius(label, 0, LV_PART_MAIN|LV_STATE_DEFAULT);
    //  lv_obj_set_style_text_color(label, lv_color_hex(0x000000), LV_PART_MAIN|LV_STATE_DEFAULT);
    //  lv_obj_set_style_text_font(label, &lv_font_montserrat_16, LV_PART_MAIN|LV_STATE_DEFAULT);
    //  lv_obj_set_style_text_opa(label, 255, LV_PART_MAIN|LV_STATE_DEFAULT);
    //  lv_obj_set_style_text_letter_space(label, 2, LV_PART_MAIN|LV_STATE_DEFAULT);
    //  lv_obj_set_style_text_line_space(label, 0, LV_PART_MAIN|LV_STATE_DEFAULT);
    //  lv_obj_set_style_text_align(label, LV_TEXT_ALIGN_CENTER, LV_PART_MAIN|LV_STATE_DEFAULT);
    //  lv_obj_set_style_bg_opa(label, 0, LV_PART_MAIN|LV_STATE_DEFAULT);
    //  lv_obj_set_style_pad_top(label, 0, LV_PART_MAIN|LV_STATE_DEFAULT);
    //  lv_obj_set_style_pad_right(label, 0, LV_PART_MAIN|LV_STATE_DEFAULT);
    //  lv_obj_set_style_pad_bottom(label, 0, LV_PART_MAIN|LV_STATE_DEFAULT);
    //  lv_obj_set_style_pad_left(label, 0, LV_PART_MAIN|LV_STATE_DEFAULT);
    //  lv_obj_set_style_shadow_width(label, 0, LV_PART_MAIN|LV_STATE_DEFAULT);

    static lv_style_t style1;
    lv_style_init(&style1);
    lv_style_set_text_font(&style1, &lv_font_montserrat_12);
    lv_obj_add_style(label, &style1, LV_STATE_DEFAULT);
}

void ui_label_set_text(lv_obj_t *label, const char *text)
{
    if (label == NULL || text == NULL)
        return;

    /* lv_label_set_text() frees and allocates the text buffer even when the
     * new string is identical.  Avoid continuous heap churn on a static UI. */
    const char *old_text = lv_label_get_text(label);
    if (old_text != NULL && strcmp(old_text, text) == 0)
        return;

    lv_label_set_text(label, text);
}

void ui_main_protocol_group_init(lv_obj_t *page, lcd_protocol_label_group_t *label_group)
{
    memset(label_group, 0, sizeof(*label_group));
    lv_obj_t *caption = lv_label_create(page);
    ui_label_init(caption, 5, 17, 38, 20, "IPv4:");
    lv_obj_set_style_text_font(caption, &lv_font_montserrat_14, LV_PART_MAIN);
    label_group->label_ipv4 = lv_label_create(page);
    ui_label_init(label_group->label_ipv4, 45, 17, 145, 20, "0.0.0.0");
    lv_obj_set_style_text_font(label_group->label_ipv4, &lv_font_montserrat_14, LV_PART_MAIN);
    lv_label_set_long_mode(label_group->label_ipv4, LV_LABEL_LONG_CLIP);
    label_group->label_version = lv_label_create(page);
    ui_label_init(label_group->label_version, 193, 17, 122, 20, "version: --");
    lv_obj_set_style_text_font(label_group->label_version, &lv_font_montserrat_12, LV_PART_MAIN);
    lv_label_set_long_mode(label_group->label_version, LV_LABEL_LONG_CLIP);
}

void ui_main_protocol_group_rotate_init(lv_obj_t *page, lcd_protocol_label_group_t *label_group)
{
    ui_main_protocol_group_init(page, label_group);
    /* Fit the address and version side by side on a 240-pixel screen. */
    lv_obj_t *caption = lv_obj_get_child(page, 0);
    lv_obj_set_style_text_font(caption, &lv_font_montserrat_12, LV_PART_MAIN);
    lv_obj_set_pos(caption, 3, 17);
    lv_obj_set_width(caption, 32);
    lv_obj_set_pos(label_group->label_ipv4, 36, 17);
    lv_obj_set_width(label_group->label_ipv4, 116);
    lv_obj_set_style_text_font(label_group->label_ipv4, &lv_font_montserrat_12, LV_PART_MAIN);
    lv_obj_set_pos(label_group->label_version, 154, 17);
    lv_obj_set_width(label_group->label_version, 120);
    lv_obj_set_style_transform_scale(label_group->label_version, 176, LV_PART_MAIN);
}

void ui_main_sample_data_group_init(lv_obj_t *page, sample_data_label_group_t *label_group)
{
#define STYLE_0 0
#define STYLE_1 1
#if STYLE_0
    static lv_obj_t *line_v[7];
    static lv_obj_t *line_h[7];
    for (int i = 0; i < 7; i++)
    {
        // Horizontal separator line
        line_v[i] = lv_line_create(lv_screen_active());
        lv_line_set_points(line_v[i], (lv_point_precise_t *)line_v_points, 2);
        lv_obj_set_pos(line_v[i], 5, 90 + 20 * i);
        lv_obj_set_size(line_v[i], 300, 4);
        lv_obj_set_style_line_color(line_v[i], lv_color_hex(0x000000), LV_PART_MAIN);

        // Voltage name label
        label_power_name[i] = lv_label_create(lv_screen_active());
        ui_label_init(label_power_name[i], 5, 92 + 20 * i, 80, label_height, power_name[i]);
    }

    // Column header labels
    lv_obj_t *vol_name_label = lv_label_create(lv_screen_active());
    ui_label_init(vol_name_label, 5 + 89, 92, 80, label_height, "    Vol");

    lv_obj_t *cur_name_label = lv_label_create(lv_screen_active());
    ui_label_init(cur_name_label, 5 + 85 * 2, 92, 80, label_height, "    Cur");

    lv_obj_t *threshold_name_label = lv_label_create(lv_screen_active());
    ui_label_init(threshold_name_label, 5 + 80 * 3, 92, 80, label_height, "Threshold");

    // Vertical separator lines
    for (int i = 0; i < 3; i++)
    {
        line_h[i] = lv_line_create(lv_screen_active());
        lv_line_set_points(line_h[i], (lv_point_precise_t *)line_h_points, 2);
        lv_obj_set_pos(line_h[i], 80 * (i + 1), 90);
        lv_obj_set_size(line_h[i], 4, 140);
        lv_obj_set_style_line_color(line_h[i], lv_color_hex(0x000000), LV_PART_MAIN);
    }

    // Sampled data labels
    for (int i = 0; i < 6; i++)
    {
        label_group->label_power_vol[i] = lv_label_create(lv_screen_active());
        ui_label_init(label_group->label_power_vol[i], 10 + 86, 94 + 20 * (i + 1), 76, 16, "null");
        label_group->label_power_cur[i] = lv_label_create(lv_screen_active());
        ui_label_init(label_group->label_power_cur[i], 10 + 83 * 2, 94 + 20 * (i + 1), 76, 16, "null");
    }
#elif STYLE_1
    static lv_obj_t *line_v[10];
    static lv_obj_t *line_h[3];

    // Column layout: Name | Vol | Cur | Lim
    const int x_name = 5;
    const int x_col1 = 80;
    const int x_col2 = 165;
    const int x_col3 = 250;

    // Rows: header + 8 data rows, plus a bottom line.
    for (int i = 0; i < 9; i++)
    {
        line_v[i] = lv_line_create(page);
        lv_line_set_points(line_v[i], table_h_landscape_points, 2);
        lv_obj_set_pos(line_v[i], 5, 50 + 20 * i);
        lv_obj_set_size(line_v[i], 310, 2);
        lv_obj_set_style_line_color(line_v[i], lv_color_hex(0x000000), LV_PART_MAIN);

        label_power_name[i] = lv_label_create(page);
        ui_label_init(label_power_name[i], x_name, 52 + 20 * i, 70, label_height, power_name[i]);
    }
    line_v[9] = lv_line_create(page);
    lv_line_set_points(line_v[9], table_h_landscape_points, 2);
    lv_obj_set_pos(line_v[9], 5, 50 + 20 * 9);
    lv_obj_set_size(line_v[9], 310, 2);
    lv_obj_set_style_line_color(line_v[9], lv_color_hex(0x000000), LV_PART_MAIN);

    // Header labels
    lv_obj_t *vol_name_label = lv_label_create(page);
    ui_label_init(vol_name_label, x_col1 + 10, 52, 70, label_height, " Vol");

    lv_obj_t *cur_name_label = lv_label_create(page);
    ui_label_init(cur_name_label, x_col2 + 10, 52, 70, label_height, " Cur");

    lv_obj_t *lim_name_label = lv_label_create(page);
    ui_label_init(lim_name_label, x_col3 + 5, 52, 70, label_height, " Lim");

    // Vertical separator lines
    line_h[0] = lv_line_create(page);
    lv_line_set_points(line_h[0], table_v_main_points, 2);
    lv_obj_set_pos(line_h[0], x_col1, 50);
    lv_obj_set_size(line_h[0], 2, 181);
    lv_obj_set_style_line_color(line_h[0], lv_color_hex(0x000000), LV_PART_MAIN);

    line_h[1] = lv_line_create(page);
    lv_line_set_points(line_h[1], table_v_main_points, 2);
    lv_obj_set_pos(line_h[1], x_col2, 50);
    lv_obj_set_size(line_h[1], 2, 181);
    lv_obj_set_style_line_color(line_h[1], lv_color_hex(0x000000), LV_PART_MAIN);

    line_h[2] = lv_line_create(page);
    lv_line_set_points(line_h[2], table_v_main_points, 2);
    lv_obj_set_pos(line_h[2], x_col3, 50);
    lv_obj_set_size(line_h[2], 2, 181);
    lv_obj_set_style_line_color(line_h[2], lv_color_hex(0x000000), LV_PART_MAIN);

    // 8 data rows
    for (int i = 0; i < 8; i++)
    {
        label_group->label_power_vol[i] = lv_label_create(page);
        ui_label_init(label_group->label_power_vol[i], x_col1 + 10, 54 + 20 * (i + 1), 70, 16, "null");

        label_group->label_power_cur[i] = lv_label_create(page);
        ui_label_init(label_group->label_power_cur[i], x_col2 + 10, 54 + 20 * (i + 1), 70, 16, "null");

        label_group->label_power_th[i] = lv_label_create(page);
        ui_label_init(label_group->label_power_th[i], x_col3 + 8, 54 + 20 * (i + 1), 57, 16, "NULL");
    }
#endif
}

void ui_main_sample_data_group_rotate_init(lv_obj_t *page, sample_data_label_group_t *label_group)
{
    static lv_obj_t *line_v[10];
    static lv_obj_t *line_h[3];

    // Portrait 240-wide compact layout: Name | Vol | Cur | Lim
    const int x_name = 5;
    const int x_col1 = 70;
    const int x_col2 = 130;
    const int x_col3 = 185;

    for (int i = 0; i < 9; i++)
    {
        line_v[i] = lv_line_create(page);
        lv_line_set_points(line_v[i], table_h_portrait_points, 2);
        lv_obj_set_pos(line_v[i], 5, 90 + 20 * i);
        lv_obj_set_size(line_v[i], 235, 2);
        lv_obj_set_style_line_color(line_v[i], lv_color_hex(0x000000), LV_PART_MAIN);

        label_power_name[i] = lv_label_create(page);
        ui_label_init(label_power_name[i], x_name, 92 + 20 * i, 62, label_height, power_name[i]);
    }
    line_v[9] = lv_line_create(page);
    lv_line_set_points(line_v[9], table_h_portrait_points, 2);
    lv_obj_set_pos(line_v[9], 5, 90 + 20 * 9);
    lv_obj_set_size(line_v[9], 235, 2);
    lv_obj_set_style_line_color(line_v[9], lv_color_hex(0x000000), LV_PART_MAIN);

    lv_obj_t *vol_name_label = lv_label_create(page);
    ui_label_init(vol_name_label, x_col1 + 2, 92, 55, label_height, " Vol");

    lv_obj_t *cur_name_label = lv_label_create(page);
    ui_label_init(cur_name_label, x_col2 + 2, 92, 50, label_height, " Cur");

    lv_obj_t *lim_name_label = lv_label_create(page);
    ui_label_init(lim_name_label, x_col3 + 2, 92, 50, label_height, " Lim");

    line_h[0] = lv_line_create(page);
    lv_line_set_points(line_h[0], table_v_main_points, 2);
    lv_obj_set_pos(line_h[0], x_col1, 90);
    lv_obj_set_size(line_h[0], 2, 181);
    lv_obj_set_style_line_color(line_h[0], lv_color_hex(0x000000), LV_PART_MAIN);

    line_h[1] = lv_line_create(page);
    lv_line_set_points(line_h[1], table_v_main_points, 2);
    lv_obj_set_pos(line_h[1], x_col2, 90);
    lv_obj_set_size(line_h[1], 2, 181);
    lv_obj_set_style_line_color(line_h[1], lv_color_hex(0x000000), LV_PART_MAIN);

    line_h[2] = lv_line_create(page);
    lv_line_set_points(line_h[2], table_v_main_points, 2);
    lv_obj_set_pos(line_h[2], x_col3, 90);
    lv_obj_set_size(line_h[2], 2, 181);
    lv_obj_set_style_line_color(line_h[2], lv_color_hex(0x000000), LV_PART_MAIN);

    for (int i = 0; i < 8; i++)
    {
        label_group->label_power_vol[i] = lv_label_create(page);
        ui_label_init(label_group->label_power_vol[i], x_col1 + 2, 94 + 20 * (i + 1), 55, 16, "null");

        label_group->label_power_cur[i] = lv_label_create(page);
        ui_label_init(label_group->label_power_cur[i], x_col2 + 2, 94 + 20 * (i + 1), 50, 16, "null");

        label_group->label_power_th[i] = lv_label_create(page);
        ui_label_init(label_group->label_power_th[i], x_col3 + 2, 94 + 20 * (i + 1), 50, 16, "NULL");
    }
}
void ui_page3_sample_data_group_init(lv_obj_t *page, sample_data_page3_label_group_t *label_group)
{
    static lv_obj_t *line_v[4];
    static lv_obj_t *line_h[3];

    // Landscape layout: Name | Vol | Cur | Lim
    const int x_name = 5;
    const int x_col1 = 80;
    const int x_col2 = 165;
    const int x_col3 = 250;

    // Header + 2 data rows + bottom line
    for (int i = 0; i < 3; i++)
    {
        line_v[i] = lv_line_create(page);
        lv_line_set_points(line_v[i], table_h_landscape_points, 2);
        lv_obj_set_pos(line_v[i], 5, 90 + 20 * i);
        lv_obj_set_size(line_v[i], 310, 2);
        lv_obj_set_style_line_color(line_v[i], lv_color_hex(0x000000), LV_PART_MAIN);

        label_power_name_page3[i] = lv_label_create(page);
        ui_label_init(label_power_name_page3[i], x_name, 92 + 20 * i, 70, label_height, power_name_page3[i]);
    }
    line_v[3] = lv_line_create(page);
    lv_line_set_points(line_v[3], table_h_landscape_points, 2);
    lv_obj_set_pos(line_v[3], 5, 90 + 20 * 3);
    lv_obj_set_size(line_v[3], 310, 2);
    lv_obj_set_style_line_color(line_v[3], lv_color_hex(0x000000), LV_PART_MAIN);

    lv_obj_t *vol_name_label = lv_label_create(page);
    ui_label_init(vol_name_label, x_col1 + 10, 92, 70, label_height, " Vol");

    lv_obj_t *cur_name_label = lv_label_create(page);
    ui_label_init(cur_name_label, x_col2 + 10, 92, 70, label_height, " Cur");

    lv_obj_t *lim_name_label = lv_label_create(page);
    ui_label_init(lim_name_label, x_col3 + 5, 92, 70, label_height, " Lim");

    line_h[0] = lv_line_create(page);
    lv_line_set_points(line_h[0], table_v_page3_points, 2);
    lv_obj_set_pos(line_h[0], x_col1, 90);
    lv_obj_set_size(line_h[0], 2, 61);
    lv_obj_set_style_line_color(line_h[0], lv_color_hex(0x000000), LV_PART_MAIN);

    line_h[1] = lv_line_create(page);
    lv_line_set_points(line_h[1], table_v_page3_points, 2);
    lv_obj_set_pos(line_h[1], x_col2, 90);
    lv_obj_set_size(line_h[1], 2, 61);
    lv_obj_set_style_line_color(line_h[1], lv_color_hex(0x000000), LV_PART_MAIN);

    line_h[2] = lv_line_create(page);
    lv_line_set_points(line_h[2], table_v_page3_points, 2);
    lv_obj_set_pos(line_h[2], x_col3, 90);
    lv_obj_set_size(line_h[2], 2, 61);
    lv_obj_set_style_line_color(line_h[2], lv_color_hex(0x000000), LV_PART_MAIN);

    for (int i = 0; i < 2; i++)
    {
        label_group->label_power_vol[i] = lv_label_create(page);
        ui_label_init(label_group->label_power_vol[i], x_col1 + 10, 94 + 20 * (i + 1), 70, 16, "null");

        label_group->label_power_cur[i] = lv_label_create(page);
        ui_label_init(label_group->label_power_cur[i], x_col2 + 10, 94 + 20 * (i + 1), 70, 16, "null");

        label_group->label_power_th[i] = lv_label_create(page);
        ui_label_init(label_group->label_power_th[i], x_col3 + 8, 94 + 20 * (i + 1), 50, 16, "NULL");
    }

    lv_mem_monitor_t mon;
    lv_mem_monitor(&mon);
    printf("LVGL Total Memory: %d Bytes\r\n", mon.total_size);
    printf("LVGL Used Memory: %d Bytes (%d%%)\r\n", mon.total_size - mon.free_size, mon.used_pct);
    printf("LVGL Free Memory: %d Bytes\r\n", mon.free_size);
}
void ui_page3_sample_data_group_rotate_init(lv_obj_t *page, sample_data_page3_label_group_t *label_group)
{
    static lv_obj_t *line_v[4];
    static lv_obj_t *line_h[3];

    // Portrait 240: Name | Vol | Cur | Lim
    const int x_name = 5;
    const int x_col1 = 70;
    const int x_col2 = 130;
    const int x_col3 = 185;

    // Header + 2 data rows + bottom line
    for (int i = 0; i < 3; i++)
    {
        line_v[i] = lv_line_create(page);
        lv_line_set_points(line_v[i], table_h_portrait_points, 2);
        lv_obj_set_pos(line_v[i], 5, 90 + 20 * i);
        lv_obj_set_size(line_v[i], 235, 2);
        lv_obj_set_style_line_color(line_v[i], lv_color_hex(0x000000), LV_PART_MAIN);

        label_power_name_page3[i] = lv_label_create(page);
        ui_label_init(label_power_name_page3[i], x_name, 92 + 20 * i, 62, label_height, power_name_page3[i]);
    }
    line_v[3] = lv_line_create(page);
    lv_line_set_points(line_v[3], table_h_portrait_points, 2);
    lv_obj_set_pos(line_v[3], 5, 90 + 20 * 3);
    lv_obj_set_size(line_v[3], 235, 2);
    lv_obj_set_style_line_color(line_v[3], lv_color_hex(0x000000), LV_PART_MAIN);

    lv_obj_t *vol_name_label = lv_label_create(page);
    ui_label_init(vol_name_label, x_col1 + 2, 92, 55, label_height, " Vol");

    lv_obj_t *cur_name_label = lv_label_create(page);
    ui_label_init(cur_name_label, x_col2 + 2, 92, 50, label_height, " Cur");

    lv_obj_t *lim_name_label = lv_label_create(page);
    ui_label_init(lim_name_label, x_col3 + 2, 92, 50, label_height, " Lim");

    line_h[0] = lv_line_create(page);
    lv_line_set_points(line_h[0], table_v_page3_points, 2);
    lv_obj_set_pos(line_h[0], x_col1, 90);
    lv_obj_set_size(line_h[0], 2, 61);
    lv_obj_set_style_line_color(line_h[0], lv_color_hex(0x000000), LV_PART_MAIN);

    line_h[1] = lv_line_create(page);
    lv_line_set_points(line_h[1], table_v_page3_points, 2);
    lv_obj_set_pos(line_h[1], x_col2, 90);
    lv_obj_set_size(line_h[1], 2, 61);
    lv_obj_set_style_line_color(line_h[1], lv_color_hex(0x000000), LV_PART_MAIN);

    line_h[2] = lv_line_create(page);
    lv_line_set_points(line_h[2], table_v_page3_points, 2);
    lv_obj_set_pos(line_h[2], x_col3, 90);
    lv_obj_set_size(line_h[2], 2, 61);
    lv_obj_set_style_line_color(line_h[2], lv_color_hex(0x000000), LV_PART_MAIN);

    for (int i = 0; i < 2; i++)
    {
        label_group->label_power_vol[i] = lv_label_create(page);
        ui_label_init(label_group->label_power_vol[i], x_col1 + 2, 94 + 20 * (i + 1), 55, 16, "null");

        label_group->label_power_cur[i] = lv_label_create(page);
        ui_label_init(label_group->label_power_cur[i], x_col2 + 2, 94 + 20 * (i + 1), 50, 16, "null");

        label_group->label_power_th[i] = lv_label_create(page);
        ui_label_init(label_group->label_power_th[i], x_col3 + 2, 94 + 20 * (i + 1), 45, 16, "NULL");
    }
}

void ui_refresh_protocol(const lcd_protocol_label_group_t *label_group, const lcd_show_t *lcd_protocol)
{
    ui_label_set_text(label_group->label_protocol, lcd_protocol->protocol);
    ui_label_set_text(label_group->label_speed_pclk, lcd_protocol->speed_pclk);
    ui_label_set_text(label_group->label_speed_hs, lcd_protocol->speed_hs);
    ui_label_set_text(label_group->label_speed_lp, lcd_protocol->speed_lp);
    ui_label_set_text(label_group->label_state, lcd_protocol->state);
    ui_label_set_text(label_group->label_ipv4, lcd_protocol->ipv4);
    if (label_group->label_version != NULL)
    {
        char version[48];
        const uint32_t value = lcd_protocol->version[1];
        snprintf(version, sizeof(version), "version: %x.%x.%x.%x",
                 (unsigned int)((value >> 24) & 0xff), (unsigned int)((value >> 16) & 0xff),
                 (unsigned int)((value >> 8) & 0xff), (unsigned int)(value & 0xff));
        ui_label_set_text(label_group->label_version, version);
    }
    if (label_group->label_ipv4 != NULL)
    {
        const uint32_t color = network_display_state == 2U ? 0x16803C :
                               network_display_state == 1U ? 0xB76A00 :
                               network_display_state == 3U ? 0xC62828 : 0x64748B;
        lv_obj_set_style_text_color(label_group->label_ipv4, lv_color_hex(color), LV_PART_MAIN);
    }
}

void ui_refresh_firmware_version(const fw_version_label_group_t *version_group, const lcd_show_t *version_data)
{
    static const char *titles[4] = {"Power Board Version", "Interface Board 1 Version", "Interface Board 2 Version", "Linux Service Version"};
    static const char hex[] = "0123456789abcdef";
    for (uint8_t slot = 0; slot < 4U; ++slot) {
        char hash[66];
        for (uint8_t i = 0; i < 32U; ++i) {
            hash[i * 2] = hex[version_data->firmware_checksum[slot][i] >> 4];
            hash[i * 2 + 1] = hex[version_data->firmware_checksum[slot][i] & 15];
        }
        hash[64] = '\0';
        char text[160];
        if (slot < 3U) {
            const uint8_t *crc = version_data->firmware_checksum[slot];
            char crc_text[16];
            snprintf(crc_text, sizeof(crc_text), "0x%02X%02X%02X%02X", crc[3], crc[2], crc[1], crc[0]);
            snprintf(text, sizeof(text), "%s: %s\nCRC32: %s", titles[slot],
                     version_data->firmware_version[slot][0] ? version_data->firmware_version[slot] : "--",
                     version_data->firmware_valid[slot] ? crc_text : "Unavailable");
            ui_label_set_text(version_group->identity[slot], text);
            continue;
        }
        snprintf(text, sizeof(text), "%s: %s\nSHA-256:\n%.32s\n%s", titles[slot],
                 version_data->firmware_version[slot][0] ? version_data->firmware_version[slot] : "--",
                 version_data->firmware_valid[slot] ? hash : "Unavailable",
                 version_data->firmware_valid[slot] ? hash + 32 : "");
        ui_label_set_text(version_group->identity[slot], text);
    }
}

void ui_main_protocol_init(lcd_show_t *lcd_protocol)
{
    lcd_protocol->protocol = protocol_name[19];
    lcd_protocol->speed_hs = "NULL";
    lcd_protocol->speed_lp = "NULL";
    lcd_protocol->speed_pclk = "NULL";
    lcd_protocol->state = "Power off";
    lcd_protocol->ipv4 = "0.0.0.0";
}
// ANCHOR - Refresh sampled data
void ui_refresh_sample_data(const sample_data_label_group_t *label_group, const lcd_show_t *lcd_protocol)
{
    static char temp_str[100];
    for (int i = 0; i < 8; i++)
    {
        /* Sampled voltage is in mV; the display formatter below uses V. */
        const float voltage = lcd_protocol->voltage[i] / 1000.0f;

        if (isnan(voltage))
        {
            snprintf(temp_str, sizeof(temp_str), "not sel");
        }
        else if (voltage == 0.0f)
        {
            snprintf(temp_str, sizeof(temp_str), "--");
        }
        else if (fabsf(voltage) >= 1.0f)
        {
            snprintf(temp_str, sizeof(temp_str), "%.3f V", (double)voltage);
        }
        else if (fabsf(voltage) >= 0.001f)
        {
            snprintf(temp_str, sizeof(temp_str), "%.3f mV", (double)voltage * 1000.0);
        }
        else
        {
            snprintf(temp_str, sizeof(temp_str), "%.3f uV", (double)voltage * 1000000.0);
        }
        ui_label_set_text(label_group->label_power_vol[i], temp_str);
    }

    for (int i = 0; i < 8; i++)
    {
        if (isnan(lcd_protocol->current[i]))
        {
            sprintf(temp_str, "not sel");
        }
        else if (lcd_protocol->current[i] == 0)
        {
            sprintf(temp_str, "--");
        }
        else if (fabs(lcd_protocol->current[i]) >= 1000)
        {
            sprintf(temp_str, "%.2f A", lcd_protocol->current[i] / 1000);
        }
        else if (fabs(lcd_protocol->current[i]) >= 1)
        {
            sprintf(temp_str, "%.2f mA", lcd_protocol->current[i] / 1);
        }
        else
        {
            sprintf(temp_str, "%.2f uA", lcd_protocol->current[i] * 1000);
        }
        ui_label_set_text(label_group->label_power_cur[i], temp_str);
        if (bsp_lim_is_enabled() && isfinite(lcd_protocol->threshold[i]) &&
            lcd_protocol->threshold[i] > 0.0)
            sprintf(temp_str, "%.2f mA", lcd_protocol->threshold[i]);
        else
            snprintf(temp_str, sizeof(temp_str), "--");
        ui_label_set_text(label_group->label_power_th[i], temp_str);
    }

    // osMutexRelease(&show_mutexHandle);
}
void ui_refresh_sample_data_page3(const sample_data_page3_label_group_t *label_group, const lcd_show_t *lcd_protocol)
{
    // osMutexAcquire(&show_mutexHandle,0);
    static char temp_str[100];
    for (int i = 6; i < 8; i++)
    {
        /* Sampled voltage is in mV; the display formatter below uses V. */
        const float voltage = lcd_protocol->voltage[i] / 1000.0f;

        if (isnan(voltage))
        {
            snprintf(temp_str, sizeof(temp_str), "not sel");
        }
        else if (voltage == 0.0f)
        {
            snprintf(temp_str, sizeof(temp_str), "0.000");
        }
        else if (fabsf(voltage) >= 1.0f)
        {
            snprintf(temp_str, sizeof(temp_str), "%.3f V", (double)voltage);
        }
        else if (fabsf(voltage) >= 0.001f)
        {
            snprintf(temp_str, sizeof(temp_str), "%.3f mV", (double)voltage * 1000.0);
        }
        else
        {
            snprintf(temp_str, sizeof(temp_str), "%.3f uV", (double)voltage * 1000000.0);
        }
        ui_label_set_text(label_group->label_power_vol[i - 6], temp_str);
        // if(i == 0)
        //     printf("vsn voltage %f \r\n",lcd_protocol->voltage[i]);
    }

    for (int i = 6; i < 8; i++)
    {
        if (isnan(lcd_protocol->current[i]))
        {
            sprintf(temp_str, "not sel");
        }
        if (lcd_protocol->current[i] == 0)
        {
            sprintf(temp_str, "--");
        }
        else if (fabs(lcd_protocol->current[i]) >= 1000)
        {
            sprintf(temp_str, "%.2f A", lcd_protocol->current[i] / 1000);
        }
        else if (fabs(lcd_protocol->current[i]) >= 1000)
        {
            sprintf(temp_str, "%.2f mA", lcd_protocol->current[i] / 1);
        }
        else
        {
            sprintf(temp_str, "%.2f uA", lcd_protocol->current[i]);
        }
        ui_label_set_text(label_group->label_power_cur[i - 6], temp_str);
        if (bsp_lim_is_enabled() && isfinite(lcd_protocol->threshold[i]) &&
            lcd_protocol->threshold[i] > 0.0)
            sprintf(temp_str, "%.2f mA", lcd_protocol->threshold[i]);
        else
            snprintf(temp_str, sizeof(temp_str), "--");
        ui_label_set_text(label_group->label_power_th[i - 6], temp_str);
    }

    // osMutexRelease(&show_mutexHandle);
}

void ui_set_protocol(lcd_show_t *lcd_show, char *protocol, char *pclk, char *hs, char *lp, char *state)
{
    if (osMutexAcquire(show_mutexHandle, 20U) != osOK)
        return;

    if (protocol != NULL)
        lcd_show->protocol = protocol;
    if (pclk != NULL)
        lcd_show->speed_pclk = pclk;
    if (hs != NULL)
        lcd_show->speed_hs = hs;
    if (lp != NULL)
        lcd_show->speed_lp = lp;
    if (state != NULL)
        lcd_show->state = state;

    osMutexRelease(show_mutexHandle);
}

void ui_set_network_info(lcd_show_t *lcd_show, uint8_t network_state,
                         const uint8_t ipv4[4])
{
    if (lcd_show == NULL || ipv4 == NULL)
        return;

    if (osMutexAcquire(show_mutexHandle, 20U) != osOK)
        return;

    network_display_state = network_state;
    switch (network_state)
    {
    case 1U:
        snprintf(network_ipv4_text, sizeof(network_ipv4_text), "Switching...");
        break;
    case 2U:
        snprintf(network_ipv4_text, sizeof(network_ipv4_text), "%u.%u.%u.%u",
                 (unsigned int)ipv4[0], (unsigned int)ipv4[1],
                 (unsigned int)ipv4[2], (unsigned int)ipv4[3]);
        break;
    case 3U:
        snprintf(network_ipv4_text, sizeof(network_ipv4_text), "WiFi failed");
        break;
    case 0U:
    default:
        snprintf(network_ipv4_text, sizeof(network_ipv4_text), "0.0.0.0");
        break;
    }

    lcd_show->ipv4 = network_ipv4_text;
    osMutexRelease(show_mutexHandle);
}

void ui_set_sample_voltage(lcd_show_t *lcd_show, const double *voltage)
{
    if (osMutexAcquire(show_mutexHandle, 20U) != osOK)
        return;

    memcpy(lcd_show->voltage, voltage, sizeof(double) * 6);

    osMutexRelease(show_mutexHandle);
}

void ui_set_sample_current(lcd_show_t *lcd_show, const double *current)
{
    if (osMutexAcquire(show_mutexHandle, 20U) != osOK)
        return;

    memcpy(lcd_show->current, current, sizeof(double) * 6);

    osMutexRelease(show_mutexHandle);
}

void ui_set_sample_threshold(lcd_show_t *lcd_show, const double *threshold)
{
    if (osMutexAcquire(show_mutexHandle, 20U) != osOK)
        return;

    memcpy(lcd_show->threshold, threshold, sizeof(double) * 8);

    osMutexRelease(show_mutexHandle);
}

void ui_clean_screen(lv_obj_t *page)
{
    lv_obj_t *act_scr = page;
    lv_obj_clean(act_scr);
}

void ui_open_machine(open_machine_group_t *label_group)
{
    page0 = lv_obj_create(NULL);
    lv_obj_set_style_bg_color(page0, lv_color_hex(0xF3F6FA), LV_PART_MAIN);
    lv_obj_remove_flag(page0, LV_OBJ_FLAG_SCROLLABLE);

    /* Persistent point arrays are required by lv_line_set_points(). */
    static const lv_point_precise_t circuit_paths[4][4] = {
        {{0, 0}, {38, 0}, {54, 16}, {90, 16}},
        {{0, 0}, {0, 22}, {18, 40}, {60, 40}},
        {{0, 0}, {30, 0}, {46, 16}, {46, 36}},
        {{0, 0}, {22, 0}, {40, 18}, {76, 18}}
    };
    for (int corner = 0; corner < 4; corner++)
    {
        const lv_align_t align = corner == 0 ? LV_ALIGN_TOP_LEFT :
                                 corner == 1 ? LV_ALIGN_TOP_RIGHT :
                                 corner == 2 ? LV_ALIGN_BOTTOM_LEFT : LV_ALIGN_BOTTOM_RIGHT;
        for (int lane = 0; lane < 2; lane++)
        {
            lv_obj_t *line = lv_line_create(page0);
            lv_line_set_points(line, circuit_paths[corner], 4);
            lv_obj_set_style_line_color(line, lv_color_hex(lane ? 0xC9DFF1 : 0x92BFE3), LV_PART_MAIN);
            lv_obj_set_style_line_width(line, 2, LV_PART_MAIN);
            lv_obj_align(line, align, (corner & 1) ? -12 - lane * 10 : 12 + lane * 10,
                         corner < 2 ? 12 + lane * 12 : -12 - lane * 12);
        }
        lv_obj_t *chip = lv_obj_create(page0);
        lv_obj_remove_style_all(chip);
        lv_obj_set_size(chip, 18, 18);
        lv_obj_set_style_radius(chip, 3, LV_PART_MAIN);
        lv_obj_set_style_border_width(chip, 2, LV_PART_MAIN);
        lv_obj_set_style_border_color(chip, lv_color_hex(0x92BFE3), LV_PART_MAIN);
        lv_obj_align(chip, align, (corner & 1) ? -18 : 18, corner < 2 ? 68 : -60);
        for (int pin = 0; pin < 3; pin++)
        {
            lv_obj_t *pad = lv_obj_create(page0);
            lv_obj_remove_style_all(pad);
            lv_obj_set_size(pad, 5, 5);
            lv_obj_set_style_radius(pad, LV_RADIUS_CIRCLE, LV_PART_MAIN);
            lv_obj_set_style_border_width(pad, 1, LV_PART_MAIN);
            lv_obj_set_style_border_color(pad, lv_color_hex(0x5AA9E6), LV_PART_MAIN);
            lv_obj_align(pad, align, (corner & 1) ? -44 - pin * 10 : 44 + pin * 10,
                             corner < 2 ? 74 : -66);
        }
    }

    /* Circuit-like accents, drawn with lightweight native objects. */
    for (int i = 0; i < 3; i++)
    {
        lv_obj_t *trace = lv_obj_create(page0);
        lv_obj_remove_style_all(trace);
        lv_obj_set_size(trace, 45 + 18 * i, 2);
        lv_obj_set_style_bg_color(trace, lv_color_hex(0xB8D9F5), LV_PART_MAIN);
        lv_obj_set_style_bg_opa(trace, LV_OPA_COVER, LV_PART_MAIN);
        lv_obj_align(trace, LV_ALIGN_TOP_LEFT, 14, 28 + 12 * i);
        lv_obj_t *dot = lv_obj_create(page0);
        lv_obj_remove_style_all(dot);
        lv_obj_set_size(dot, 6, 6);
        lv_obj_set_style_radius(dot, LV_RADIUS_CIRCLE, LV_PART_MAIN);
        lv_obj_set_style_bg_color(dot, lv_color_hex(0x5AA9E6), LV_PART_MAIN);
        lv_obj_set_style_bg_opa(dot, LV_OPA_COVER, LV_PART_MAIN);
        lv_obj_align(dot, LV_ALIGN_TOP_LEFT, 57 + 18 * i, 26 + 12 * i);
        lv_obj_t *accent = lv_obj_create(page0);
        lv_obj_remove_style_all(accent);
        lv_obj_set_size(accent, 32 + 16 * i, 3);
        lv_obj_set_style_bg_color(accent, lv_color_hex(0xB8D9F5), LV_PART_MAIN);
        lv_obj_set_style_bg_opa(accent, LV_OPA_COVER, LV_PART_MAIN);
        lv_obj_align(accent, LV_ALIGN_BOTTOM_RIGHT, -14, -24 - 12 * i);
    }

    label_group->label_logo = lv_label_create(page0);
    lv_label_set_text(label_group->label_logo, "GCV5");
    lv_label_set_long_mode(label_group->label_logo, LV_LABEL_LONG_WRAP);
    lv_obj_set_size(label_group->label_logo, 220, 58);
    lv_obj_set_style_text_align(label_group->label_logo, LV_TEXT_ALIGN_CENTER, LV_PART_MAIN);
    lv_obj_set_style_text_color(label_group->label_logo, lv_color_hex(0x1565C0), LV_PART_MAIN);
    lv_obj_align(label_group->label_logo, LV_ALIGN_CENTER, 0, -6);
    static lv_style_t style1;
    lv_style_init(&style1);
    lv_style_set_text_font(&style1, &lv_font_montserrat_48);

    lv_obj_add_style(label_group->label_logo, &style1, LV_STATE_DEFAULT);
    lv_obj_t *subtitle = lv_label_create(page0);
    ui_label_init(subtitle, 0, 0, 200, 18, "POWER CONTROL");
    lv_obj_set_style_text_color(subtitle, lv_color_hex(0x64748B), LV_PART_MAIN);
    lv_obj_set_style_text_align(subtitle, LV_TEXT_ALIGN_CENTER, LV_PART_MAIN);
    lv_obj_align(subtitle, LV_ALIGN_CENTER, 0, 36);

    lv_screen_load_anim(page0, LV_SCR_LOAD_ANIM_NONE, 0, 0, true);
}
// ANCHOR - UI initialization
void ui_main_init(lcd_show_t *lcd_protocol, lcd_protocol_label_group_t *p_group, sample_data_label_group_t *s_group)
{
    // Background theme
    page1 = lv_obj_create(NULL);
    lv_obj_set_size(page1, LV_HOR_RES, LV_VER_RES);
    lv_obj_set_style_bg_color(page1, lv_color_hex(0xFFFFFF), LV_PART_MAIN);
    lv_obj_set_style_text_color(page1, lv_color_hex(0x000000), LV_PART_MAIN);

    // Main page widget initialization

    ui_main_protocol_init(lcd_protocol);
    ui_main_protocol_group_init(page1, p_group);
    ui_main_sample_data_group_init(page1, s_group);
    ui_style_power_table(page1, s_group);
}

void ui_main_rotate_init(lcd_show_t *lcd_protocol, lcd_protocol_label_group_t *p_group, sample_data_label_group_t *s_group)
{
    // Background theme
    rotate_page1 = lv_obj_create(NULL);
    lv_obj_set_size(rotate_page1, LV_HOR_RES, LV_VER_RES); // LVGL logical space is 240x320
    lv_obj_set_style_bg_color(rotate_page1, lv_color_hex(0xFFFFFF), LV_PART_MAIN);
    lv_obj_set_style_text_color(rotate_page1, lv_color_hex(0x000000), LV_PART_MAIN);

    // Main page widget initialization
    ui_main_protocol_init(lcd_protocol);
    ui_main_protocol_group_rotate_init(rotate_page1, p_group);
    ui_main_sample_data_group_rotate_init(rotate_page1, s_group);
    ui_style_power_table(rotate_page1, s_group);
}

void ui_page3_init(lcd_show_t *lcd_protocol, lcd_protocol_label_group_t *p_group, sample_data_page3_label_group_t *s_group)
{
    // Background theme
    page3 = lv_obj_create(NULL);
    lv_obj_set_size(page3, LV_HOR_RES, LV_VER_RES); // LVGL logical space is 320x240
    lv_obj_set_style_bg_color(page3, lv_color_hex(0xFFFFFF), LV_PART_MAIN);
    lv_obj_set_style_text_color(page3, lv_color_hex(0x000000), LV_PART_MAIN);

    // Main page widget initialization

    ui_main_protocol_init(lcd_protocol);
    /* Keep the former ELVDD/ELVSS page available as a blank page. */
    memset(p_group, 0, sizeof(*p_group));
    memset(s_group, 0, sizeof(*s_group));
}
// Rotate
void ui_page3_rotate_init(lcd_show_t *lcd_protocol, lcd_protocol_label_group_t *p_group, sample_data_page3_label_group_t *s_group)
{
    // Background theme
    rotate_page3 = lv_obj_create(NULL);

    lv_obj_set_size(rotate_page3, LV_HOR_RES, LV_VER_RES); // LVGL logical space is 240x320
    lv_obj_set_style_bg_color(rotate_page3, lv_color_hex(0xFFFFFF), LV_PART_MAIN);
    lv_obj_set_style_text_color(rotate_page3, lv_color_hex(0x000000), LV_PART_MAIN);

    // Use the dedicated rotated layout functions
    ui_main_protocol_init(lcd_protocol);
    memset(p_group, 0, sizeof(*p_group));
    memset(s_group, 0, sizeof(*s_group));
}
void ui_sub_init(fw_version_label_group_t *version_group)
{
    page2 = lv_obj_create(NULL);
    lv_obj_set_size(page2, LV_HOR_RES, LV_VER_RES);
    lv_obj_set_style_pad_all(page2, 0, LV_PART_MAIN);
    memset(version_group, 0, sizeof(*version_group));
    for (uint8_t slot = 0; slot < 4U; ++slot) {
        version_group->identity[slot] = lv_label_create(page2);
        lv_obj_set_pos(version_group->identity[slot], 4, 4 + slot * 48);
        lv_obj_set_width(version_group->identity[slot], LV_HOR_RES - 12);
        lv_obj_set_style_text_font(version_group->identity[slot], &lv_font_montserrat_12, LV_PART_MAIN);
        lv_label_set_text(version_group->identity[slot], "Query firmware versions from Linux");
    }
    return;
#if 0 /* Old version/IP labels removed from this screen. */
    // lv_obj_add_flag(page2, LV_OBJ_FLAG_HIDDEN);
    lv_obj_set_size(page2, LV_HOR_RES, LV_VER_RES);
    // lv_obj_set_style_bg_color(page1, lv_color_hex(0xFFFFFF), LV_PART_MAIN);
    // lv_obj_set_style_text_color(page1, lv_color_hex(0x000000), LV_PART_MAIN);

    // ui_main_protocol_init(&lcd_show);
    // ui_main_protocol_group_init(page2,&lcd_protocol_group);
    // ui_main_sample_data_group_init(page2,&sample_data_group);

    // lv_screen_load_anim(page2, LV_SCR_LOAD_ANIM_NONE, 0, 0, false);

    // Firmware version labels
    lv_obj_t *label_0 = lv_label_create(page2);
    ui_label_init(label_0, x_line_0, y_line_0, 160, label_height, "	- Meter BL Version");
    lv_obj_t *label_1 = lv_label_create(page2);
    ui_label_init(label_1, x_line_0, y_line_1, 160, label_height, "	- Meter Version");
    lv_obj_t *label_2 = lv_label_create(page2);
    ui_label_init(label_2, x_line_0, y_line_2, 160, label_height, "	- Main BL Version");
    lv_obj_t *label_3 = lv_label_create(page2);
    ui_label_init(label_3, x_line_0, y_line_3, 160, label_height, "	- Main Version");
    lv_obj_t *label_4 = lv_label_create(page2);
    ui_label_init(label_4, x_line_0, y_line_4, 160, label_height, "	- Meter Hardware Num");
    lv_obj_t *label_5 = lv_label_create(page2);
    ui_label_init(label_5, x_line_0, y_line_5, 160, label_height, "	- Main Hardware Num");
    // lubancat IP header
    lv_obj_t *label_6 = lv_label_create(page2);
    ui_label_init(label_6, x_line_0, y_line_5 + label_height, 160, label_height, "	- lubancat IP");
    // GC5.0 IP header
    lv_obj_t *label_7 = lv_label_create(page2);
    ui_label_init(label_7, x_line_0, y_line_5 + label_height * 2, 160, label_height, "	- GC5.0 IP");

    version_group->label_meter_bl_version = lv_label_create(page2);
    ui_label_init(version_group->label_meter_bl_version, x_line_0 + 160, y_line_0, 160, label_height, "-.-.-.-");
    version_group->label_meter_version = lv_label_create(page2);
    ui_label_init(version_group->label_meter_version, x_line_1 + 160, y_line_1, 160, label_height, "-.-.-.-");
    version_group->label_main_bl_version = lv_label_create(page2);
    ui_label_init(version_group->label_main_bl_version, x_line_2 + 160, y_line_2, 160, label_height, "-.-.-.-");
    version_group->label_main_version = lv_label_create(page2);
    ui_label_init(version_group->label_main_version, x_line_3 + 160, y_line_3, 160, label_height, "-.-.-.-");
    version_group->label_meter_hw_num = lv_label_create(page2);
    ui_label_init(version_group->label_meter_hw_num, x_line_4 + 160, y_line_4, 160, label_height, "-.-.-.-");
    version_group->label_main_hw_num = lv_label_create(page2);
    ui_label_init(version_group->label_main_hw_num, x_line_5 + 160, y_line_5, 160, label_height, "-.-.-.-");
    // lubancat IP data label
    version_group->label_lubancat_ip = lv_label_create(page2);
    ui_label_init(version_group->label_lubancat_ip, x_line_5 + 160, y_line_5 + label_height, 160, label_height, "0.0.0.0");

    // GC5.0 IP data label
    version_group->label_gc5_ip = lv_label_create(page2);
    ui_label_init(version_group->label_gc5_ip, x_line_5 + 160, y_line_5 + label_height * 2, 160, label_height, "0.0.0.0");
#endif
}
// Rotate display

// ANCHOR - Page switch function, uses the LVGL animation API to switch pages
void widget_change()
{

    extern __IO uint8_t current_page;
    current_page = (current_page + 1) % MAX_PAGE;

    // Long-running/blocking work runs outside the critical section
    if (current_page == PAGE_0)
    {
        lv_screen_load_anim(page1, LV_SCR_LOAD_ANIM_OVER_LEFT, 100, 100, false);
    }
    else if (current_page == PAGE_1)
    {
        lv_screen_load_anim(page3, LV_SCR_LOAD_ANIM_OVER_LEFT, 100, 100, false);
    }
    else if (current_page == PAGE_2)
    {
        lv_screen_load_anim(page2, LV_SCR_LOAD_ANIM_OVER_LEFT, 100, 100, false);
    }
}
void ui_load_page_1()
{
    lv_screen_load_anim(page1, LV_SCR_LOAD_ANIM_OVER_LEFT, 100, 100, false);
    printf("Loaded page1 (Main Page) with animation.\r\n");
}

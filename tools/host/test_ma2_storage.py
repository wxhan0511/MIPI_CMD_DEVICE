"""Execute actual mA2 storage/selection functions with simulated Flash."""
from pathlib import Path
import subprocess
import tempfile

root = Path(__file__).resolve().parents[2]
source = (root/'Bsp/bsp_calibration.c').read_text(encoding='utf-8')
code = source[source.index('#define MA2_MAGIC'):source.index('/*==================== 5. Static private variables')]
start = code.index('HAL_StatusTypeDef calibration_channel_save(')
end = code.index('static bool ma2_valid(', start)
code = code[:start] + code[end:]  # Single-rail API has its own actual-C harness.
sampling = (root/'Bsp/bsp_ads1256_ctl.c').read_text(encoding='utf-8')
mapping = sampling.split('        /* Only eight power-current channels', 1)[1].split('\n        if (r_d_mode', 1)[0]
mapping = '        /* Only eight power-current channels' + mapping
prefix = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <string.h>
#include <stdio.h>
#include <math.h>
#define W25Q256_CALIBRATION_START 0
typedef int HAL_StatusTypeDef;
#define HAL_OK 0
#define HAL_ERROR 1
typedef struct { uint32_t reserved[4]; } calibration_data_t;
static struct { calibration_data_t data; } g_calibration_manager;
static unsigned char flash[0x4000];
static calibration_data_t disk;
static int write_fail, save_fail, corrupt;
static uint32_t calibration_calculate_crc32(uint8_t *data, uint32_t n) {
 uint32_t crc=2166136261U;for(uint32_t i=0;i<n;i++)crc=(crc^data[i])*16777619U;return crc;
}
static int bsp_flash_write(uint8_t *data,uint32_t addr,uint32_t n) {
 if(write_fail)return 0;memcpy(flash+addr,data,n);if(corrupt)flash[addr]^=1;return 1;
}
static void bsp_flash_read(uint8_t *data,uint32_t addr,uint32_t n) {memcpy(data,flash+addr,n);}
static int calibration_save(void) { if(save_fail)return HAL_ERROR;disk=g_calibration_manager.data;return HAL_OK; }
enum { VCC_RLY, IOVCC_RLY, VSP_RLY, VSN_RLY, AVDD_RLY, VDD_RLY, ELVDD_RLY, ELVSS_RLY };
enum { GEAR_mA=1, GEAR_uA=0 };
static int selected_gear=GEAR_mA;
static int bsp_rly_get_gear_isr(int r) {return selected_gear;}
static float current_zero_b[8][3];
static unsigned current_zero_slot(unsigned rail) {return selected_gear==GEAR_mA ? 0 : 1;}
'''
code += '\nstatic float sample_gain(unsigned i, unsigned sample_ch_sel, float raw_sample) {\nfloat gain=-99, offset=-99;\n' + mapping + '\nreturn gain;\n}\n'
tests = r'''
int main(void) {
 float v[40],g,b;
 for(int i=0;i<8;i++){v[5*i]=.1f;v[5*i+1]=.001f;v[5*i+2]=.2f;v[5*i+3]=.002f;v[5*i+4]=.15f;}
 calibration_ma2_load();assert(!calibration_ma2_select(0,.1f,&g,&b));
 assert(calibration_ma2_save(v)==HAL_OK);
 for(int i=0;i<8;i++){
  assert(calibration_ma2_select(i,.1f,&g,&b)&&g==.1f&&b==.001f);
  assert(calibration_ma2_select(i,.15f,&g,&b)&&g==.1f);
  assert(calibration_ma2_select(i,.2f,&g,&b)&&g==.2f&&b==.002f);
 }
 assert(!calibration_ma2_select(8,.2f,&g,&b));
 for(unsigned i=3;i<=7;i++)assert(sample_gain(i,0,.2f)==.2f);
 assert(sample_gain(1,7,.1f)==.1f && sample_gain(1,2,.2f)==.2f && sample_gain(1,3,.2f)==.2f);
 assert(sample_gain(0,0,.2f)==-99 && sample_gain(1,4,.2f)==-99);
 selected_gear=GEAR_uA;assert(sample_gain(3,0,.2f)==-99 && sample_gain(1,7,.2f)==-99);selected_gear=GEAR_mA;
 for(unsigned r=0;r<8;r++)ma2_values[r*5+2]=(float)(r+1);
 for(unsigned i=3;i<=6;i++)assert(sample_gain(i,0,.2f)==(float)(i-2));
 assert(sample_gain(7,0,.2f)==6 && sample_gain(1,7,.2f)==5);
 assert(sample_gain(1,2,.2f)==7 && sample_gain(1,3,.2f)==8);
 ma2_loaded=false;memset(ma2_values,0,sizeof(ma2_values));g_calibration_manager.data=disk;
 calibration_ma2_load();assert(calibration_ma2_select(6,.2f,&g,&b)&&g==.2f);
 unsigned old_slot=disk.reserved[2];v[0]=.3f;write_fail=1;
 assert(calibration_ma2_save(v)==HAL_ERROR);write_fail=0;corrupt=1;
 assert(calibration_ma2_save(v)==HAL_ERROR);corrupt=0;save_fail=1;
 assert(calibration_ma2_save(v)==HAL_ERROR);save_fail=0;
 g_calibration_manager.data=disk;calibration_ma2_load();
 assert(calibration_ma2_select(0,.1f,&g,&b)&&g==.1f);
 assert(calibration_ma2_save(v)==HAL_OK && disk.reserved[2]!=old_slot);
 calibration_ma2_load();assert(calibration_ma2_select(0,.1f,&g,&b)&&g==.3f);
 flash[MA2_SLOT(disk.reserved[2])]^=1;calibration_ma2_load();assert(!ma2_loaded);
 v[0]=-1;assert(calibration_ma2_save(v)==HAL_ERROR);
 float v3[64];
 for(int i=0;i<8;i++){
  v3[i*8]=.1f;v3[i*8+1]=.001f;v3[i*8+2]=.2f;v3[i*8+3]=.002f;
  v3[i*8+4]=.3f;v3[i*8+5]=.003f;v3[i*8+6]=.075f;v3[i*8+7]=.175f;
 }
 assert(calibration_ma3_save(v3)==HAL_OK);calibration_ma2_load();
 for(int i=0;i<8;i++){
  assert(calibration_ma2_select(i,.075f,&g,&b)&&g==.1f);
  assert(calibration_ma2_select(i,.1f,&g,&b)&&g==.2f);
  assert(calibration_ma2_select(i,.175f,&g,&b)&&g==.2f);
  assert(calibration_ma2_select(i,.2f,&g,&b)&&g==.3f);
 }
 v3[7]=.01f;assert(calibration_ma3_save(v3)==HAL_ERROR);v3[7]=.175f;
 v3[4]=-1;assert(calibration_ma3_save(v3)==HAL_ERROR);v3[4]=.3f;
 old_slot=disk.reserved[2];v3[0]=.4f;save_fail=1;
 assert(calibration_ma3_save(v3)==HAL_ERROR);save_fail=0;
 g_calibration_manager.data=disk;calibration_ma2_load();
 assert(calibration_ma2_select(0,.05f,&g,&b)&&g==.1f);
 assert(calibration_ma3_save(v3)==HAL_OK && disk.reserved[2]!=old_slot);
 calibration_ma2_load();assert(calibration_ma2_select(0,.05f,&g,&b)&&g==.4f);
 v[0]=.1f;assert(calibration_ma2_save(v)==HAL_OK);calibration_ma2_load();
 assert(!ma3_active && calibration_ma2_select(0,.2f,&g,&b)&&g==.2f);
 puts("PASS: ma3 reboot, thresholds, invalid inputs, rollback and ma2 downgrade");
 puts("PASS: mA2 dual slots, write/readback/commit failure, reboot CRC, eight rails, threshold selection");
}
'''
with tempfile.TemporaryDirectory() as d:
    path = Path(d)/'test.c'
    path.write_text(prefix+code+tests)
    exe = Path(d)/'test.exe'
    subprocess.run(['gcc', str(path), '-o', str(exe), '-lm'], check=True)
    subprocess.run([str(exe)], check=True)

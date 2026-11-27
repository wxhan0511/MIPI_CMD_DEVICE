"""Compile actual single-rail storage functions with in-memory Flash mocks."""
from pathlib import Path
import re
import subprocess
import tempfile

root=Path(__file__).resolve().parents[2]
source=(root/'Bsp/bsp_calibration.c').read_text(encoding='utf-8')
code=source[source.index('#define MA2_MAGIC'):source.index('/*==================== 5. Static private variables')]
fields={}
for group,name,arr in re.findall(r'cal->(ad_data|da_data)\.(\w+)(\[)?',code):
    fields.setdefault(group,{})[name]='[8]' if arr else ''
struct='typedef struct { uint32_t reserved[4];'
for group,members in fields.items():
    struct+='struct {'+''.join('float '+n+a+';' for n,a in members.items())+'} '+group+';'
struct+='} calibration_data_t;\n'
prefix=r'''
#include <stdint.h>
#include <stdbool.h>
#include <stdio.h>
#include <string.h>
#include <math.h>
#include <assert.h>
#define W25Q256_CALIBRATION_START 0
typedef int HAL_StatusTypeDef;
#define HAL_OK 0
#define HAL_ERROR 1
'''+struct+r'''
static struct {calibration_data_t data;} g_calibration_manager;
static uint8_t flash[0x4000];
static int fail;
static uint32_t calibration_calculate_crc32(uint8_t *p,unsigned n){uint32_t c=0;while(n--)c=c*31+*p++;return c;}
static int bsp_flash_write(uint8_t*p,unsigned addr,unsigned n){memcpy(flash+addr,p,n);return 1;}
static void bsp_flash_read(uint8_t*p,unsigned addr,unsigned n){memcpy(p,flash+addr,n);}
static int calibration_save(void){return fail;}
HAL_StatusTypeDef calibration_ma3_save(const float values[64]);
'''
test=r'''
int main(void){
 calibration_data_t *cal=&g_calibration_manager.data,old,expected;
 memset(cal,0,sizeof(*cal));
 float ua[4]={.1f,.002f,.2f,.003f};
 float *ks[]={&cal->ad_data.ch3_gain_ua,&cal->ad_data.ch4_gain_ua,&cal->ad_data.ch5_gain_ua,&cal->ad_data.ch6_gain_ua,&cal->ad_data.ch1_gain_ua[7],&cal->ad_data.ch7_gain_ua,&cal->ad_data.ch1_gain_ua[2],&cal->ad_data.ch1_gain_ua[3]};
 for(int r=0;r<8;r++){
  old=*cal;assert(calibration_channel_save(3,r,ua)==HAL_OK);assert(*ks[r]==.1f);
  expected=*cal;fail=1;ua[0]=.4f;assert(calibration_channel_save(3,r,ua)==HAL_ERROR);assert(memcmp(cal,&expected,sizeof(expected))==0);fail=0;ua[0]=.1f;
 }
 old=*cal;float v[4]={2,3,4,5};
 assert(calibration_channel_save(1,4,v)==HAL_OK);expected=old;
 expected.da_data.avdd_set_gain=2;expected.da_data.avdd_set_offset=3;
 expected.ad_data.ch0_gain[6]=4000;expected.ad_data.ch0_offset[6]=5;
 assert(memcmp(cal,&expected,sizeof(expected))==0);
 float all[64];for(int r=0;r<8;r++){float a[]={.1f,0,.2f,0,.3f,0,.1f,.2f};memcpy(all+r*8,a,sizeof(a));}
 assert(calibration_ma3_save(all)==HAL_OK);
 float one[]={.4f,.01f,.5f,.02f,.6f,.03f,.15f,.25f};
 assert(calibration_channel_save(5,4,one)==HAL_OK);memcpy(all+32,one,sizeof(one));assert(memcmp(ma2_values,all,sizeof(all))==0);
 calibration_ma2_load();assert(memcmp(ma2_values,all,sizeof(all))==0);
 old=*cal;fail=1;one[0]=.8f;assert(calibration_channel_save(5,4,one)==HAL_ERROR);assert(memcmp(cal,&old,sizeof(old))==0);assert(memcmp(ma2_values,all,sizeof(all))==0);fail=0;
 float two[40];for(int r=0;r<8;r++){float a[]={.1f,.01f,.3f,.03f,.2f};memcpy(two+r*5,a,sizeof(a));}
 assert(calibration_ma2_save(two)==HAL_OK);assert(calibration_channel_save(5,4,one)==HAL_OK);
 for(int r=0;r<8;r++)if(r!=4){float k,b;assert(calibration_ma2_select(r,.1f,&k,&b)&&k==.1f&&b==.01f);assert(calibration_ma2_select(r,.3f,&k,&b)&&k==.3f&&b==.03f);}
 assert(calibration_channel_save(3,8,ua)==HAL_ERROR);
 one[6]=one[7];assert(calibration_channel_save(5,0,one)==HAL_ERROR);
 puts("PASS single-rail voltage/uA/mA3, preserve other channels, rollback, reboot, ma2 migration, invalid inputs");
}
'''
with tempfile.TemporaryDirectory() as d:
    p=Path(d);(p/'test.c').write_text(prefix+code+test)
    subprocess.run(['gcc',str(p/'test.c'),'-o',str(p/'test.exe'),'-lm'],check=True)
    subprocess.run([str(p/'test.exe')],check=True)

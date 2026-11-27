"""Compile and execute the actual WRITE_CALI_DATA case with mocked Flash/RTOS."""
from pathlib import Path
import re
import subprocess
import tempfile

root = Path(__file__).resolve().parents[2]
source = (root / 'Task/task_sample.c').read_text(encoding='utf-8')
case = source.split('        case WRITE_CALI_DATA:', 1)[1].split('\n        default:', 1)[0]
fields = {}
for group, field, index in re.findall(r'cal->(da_data|ad_data)\.(\w+)(\[[^\]]+\])?', case):
    fields.setdefault(group, {})[field] = '[8]' if index else ''
struct = 'typedef struct {\n'
for group, members in fields.items():
    struct += 'struct { ' + ''.join('float '+name+array+';' for name,array in members.items()) + '} '+group+';\n'
struct += 'uint32_t reserved[4]; } calibration_data_t;\n'
prefix = '''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <string.h>
#include <math.h>
#define M_SPI_DEBUG(...) ((void)0)
#define POWER_CMD_STATUS_FAILED 1
#define POWER_CMD_STATUS_SUCCESS 0
#define NORMAL_LOOP_EVENT 0
#define HAL_OK 0
#define WRITE_CALI_GROUP 0x2C
'''
harness = '''
static struct { calibration_data_t data; } g_calibration_manager;
static struct { int cmd_type; } g_sample_task;
static uint8_t meter_rx_buf[64], meter_tx_buf[64];
static uint32_t tick;
static int saves, fail_save;
static uint32_t HAL_GetTick(void) { return tick; }
static void task_com_resume(void) {}
static int calibration_save(void) { ++saves; return fail_save; }
static float extension[40];
static int calibration_ma2_save(const float *v) { ++saves; if(fail_save)return 1; memcpy(extension,v,sizeof(extension)); return 0; }
static float extension3[64];
static int calibration_ma3_save(const float *v) { ++saves; if(fail_save)return 1; memcpy(extension3,v,sizeof(extension3)); return 0; }
static void print_all_calibration_data(void) {}
static void handle(void) { switch (1) { case 1:
CASE
} }
static void send_packet(int packet, float *values) {
 g_sample_task.cmd_type=0x24;
 memset(meter_tx_buf,0,64); meter_rx_buf[2]=packet;
 if(packet<8) memcpy(meter_rx_buf+3, values+packet*10,40);
 handle();
}
static void send_group(int group,int packet,float *values) {
 memset(meter_tx_buf,0,64);g_sample_task.cmd_type=WRITE_CALI_GROUP;
 meter_rx_buf[2]=group;meter_rx_buf[3]=packet;
 memcpy(meter_rx_buf+4,values+packet*10,40);handle();
}
int main(void) {
 float v[80]; for(int i=0;i<80;i++)v[i]=(float)(i+1);
 send_packet(7,v); assert(meter_tx_buf[2]==1 && saves==0);
 send_packet(0,v); send_packet(2,v); assert(meter_tx_buf[2]==1 && saves==0);
 send_packet(0,v); tick+=5001; send_packet(1,v); assert(meter_tx_buf[2]==1);
 v[0]=NAN; send_packet(0,v); assert(meter_tx_buf[2]==1); v[0]=1;
 v[2]=0; send_packet(0,v); assert(meter_tx_buf[2]==1); v[2]=3;
 for(int n=0;n<8;n++){send_packet(n,v);assert(meter_tx_buf[2]==0);}
 assert(saves==1);
 calibration_data_t *cal=&g_calibration_manager.data;
 assert(cal->ad_data.ch7_gain_ua1==75 && cal->ad_data.ch7_offset_ua1==76);
 assert(cal->ad_data.ch6_gain==39 && cal->ad_data.ch6_offset==40);
 assert(cal->ad_data.ch1_gain[3]==47 && cal->ad_data.ch1_gain_ua1[3]==79);
 assert(cal->ad_data.ch0_gain[6]==25000); /* AVDD voltage pair */
 calibration_data_t old=*cal;
 fail_save=1; v[0]=2;
 for(int n=0;n<8;n++)send_packet(n,v);
 assert(meter_tx_buf[2]==1 && saves==2 && memcmp(cal,&old,sizeof(old))==0);
 send_packet(7,v); assert(meter_tx_buf[2]==1 && saves==2);
 fail_save=0;
 float subset[40];for(int i=0;i<40;i++)subset[i]=101+i;
 old=*cal;
 for(int n=0;n<2;n++)send_group(2,n,subset);
 assert(saves==3 && meter_tx_buf[2]==0 && meter_tx_buf[3]==0x43 && meter_tx_buf[4]==2);
 assert(cal->ad_data.ch3_gain==101 && cal->ad_data.ch1_offset[3]==116);
 assert(memcmp(&cal->da_data,&old.da_data,sizeof(cal->da_data))==0);
 assert(cal->ad_data.ch0_gain[0]==old.ad_data.ch0_gain[0]);
 assert(cal->ad_data.ch3_gain_ua==old.ad_data.ch3_gain_ua);
 old=*cal;
 for(int n=0;n<4;n++)send_group(3,n,subset);
 assert(saves==4 && cal->ad_data.ch7_offset_ua1==128);
 assert(cal->ad_data.ch3_gain==old.ad_data.ch3_gain);
 assert(cal->ad_data.ch3_gain_ua==101 && cal->ad_data.ch3_gain_ua1==117);
 old=*cal;
 for(int n=0;n<4;n++)send_group(1,n,subset);
 assert(saves==5 && cal->da_data.vcc_set_gain==101);
 assert(cal->ad_data.ch0_gain[0]==117000);
 assert(cal->ad_data.ch3_gain==old.ad_data.ch3_gain && cal->ad_data.ch3_gain_ua1==old.ad_data.ch3_gain_ua1);
  send_group(6,0,subset);assert(meter_tx_buf[2]==1 && saves==5);
 send_group(1,0,subset);send_group(3,1,subset);assert(meter_tx_buf[2]==1 && saves==5);
 old=*cal;fail_save=1;
 for(int n=0;n<2;n++)send_group(2,n,v);
  assert(meter_tx_buf[2]==1 && memcmp(cal,&old,sizeof(old))==0);
  fail_save=0;int before=saves;
  for(int i=0;i<40;i++)subset[i]=(i%5==0||i%5==2)?0.2f:0.0f;
  for(int n=0;n<4;n++)send_group(4,n,subset);
  assert(saves==before+1 && meter_tx_buf[2]==0 && meter_tx_buf[4]==4);
  assert(memcmp(extension,subset,sizeof(extension))==0 && memcmp(cal,&old,sizeof(old))==0);
  subset[2]=-1;send_group(4,0,subset);assert(meter_tx_buf[2]==1);subset[2]=0.2f;
  send_group(4,0,subset);tick+=5001;send_group(4,1,subset);assert(meter_tx_buf[2]==1);
  fail_save=1;
  for(int n=0;n<4;n++)send_group(4,n,subset);
  assert(meter_tx_buf[2]==1 && memcmp(cal,&old,sizeof(old))==0);
  fail_save=0;before=saves;
  float v3[70]={0};for(int i=0;i<64;i++)v3[i]=(i%8==0||i%8==2||i%8==4)?0.2f:0;
  for(int i=0;i<8;i++){v3[i*8+6]=.075f;v3[i*8+7]=.175f;}
  for(int n=0;n<7;n++)send_group(5,n,v3);
  assert(saves==before+1 && meter_tx_buf[2]==0 && meter_tx_buf[4]==5 && meter_tx_buf[5]==6);
  assert(memcmp(extension3,v3,sizeof(extension3))==0);
  /* Gain validation must use absolute index across 10-float packet boundaries. */
  v3[12]=-1;send_group(5,0,v3);send_group(5,1,v3);assert(meter_tx_buf[2]==1);v3[12]=.2f;
  send_group(5,0,v3);send_group(5,2,v3);assert(meter_tx_buf[2]==1);
  fail_save=1;for(int n=0;n<7;n++)send_group(5,n,v3);assert(meter_tx_buf[2]==1);
  return 0;
}
'''.replace('CASE', case)
with tempfile.TemporaryDirectory() as folder:
    c = Path(folder) / 'test.c'
    exe = Path(folder) / 'test.exe'
    c.write_text(prefix + struct + harness, encoding='utf-8')
    subprocess.run(['gcc', '-std=c99', str(c), '-o', str(exe)], check=True)
    subprocess.run([str(exe)], check=True)
print('PASS: actual C case: ordering, timeout, NaN/zero rejection, mapping/signs, flash failure rollback')

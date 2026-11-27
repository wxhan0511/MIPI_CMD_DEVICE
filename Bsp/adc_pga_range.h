#ifndef ADC_PGA_RANGE_H
#define ADC_PGA_RANGE_H
#include <stdint.h>

/* Current autoranging is limited to x1, x2, x4 and x8. */
enum { ADC_PGA_MAX_CODE = 3, ADC_PGA_FULL_SCALE = 8388608 };
typedef struct {
    uint8_t gain, low_count, near_full;
} adc_pga_range_t;

static inline void adc_pga_observe(adc_pga_range_t *s, int32_t code)
{
    const uint32_t magnitude = (uint32_t)(code < 0 ? -code : code);
    const uint32_t scaled = magnitude * 100U;
    const uint32_t limit = 80U * ADC_PGA_FULL_SCALE;
    s->near_full = scaled >= 95U * ADC_PGA_FULL_SCALE;
    if (s->near_full) {
        s->gain = 0;
        s->low_count = 0;
    } else if (scaled >= limit) {
        if (s->gain) --s->gain;
        s->low_count = 0;
    } else if (scaled < 20U * ADC_PGA_FULL_SCALE && s->gain < ADC_PGA_MAX_CODE) {
        if (++s->low_count == 4U) {
            ++s->gain;
            s->low_count = 0;
        }
    } else s->low_count = 0;
}

/* Called only after checking whether observe() requested a gain change. */
static inline int adc_pga_publishable(const adc_pga_range_t *s, int32_t code)
{
    const uint32_t magnitude = (uint32_t)(code < 0 ? -code : code);
    return code != 0 && !s->low_count && !s->near_full &&
           magnitude * 100U < 80U * ADC_PGA_FULL_SCALE;
}
#endif

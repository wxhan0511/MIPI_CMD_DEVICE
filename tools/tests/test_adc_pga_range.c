#include <assert.h>
#include "../../Bsp/adc_pga_range.h"

int main(void)
{
    adc_pga_range_t a = {0}, b = {0};
    for (unsigned stage = 0; stage < 3; ++stage) {
        for (unsigned n = 1; n <= 3; ++n) {
            adc_pga_observe(&a, -1677721);
            assert(a.gain == stage && a.low_count == n);
            assert(!adc_pga_publishable(&a, -1677721));
        }
        adc_pga_observe(&a, 1677721);
        assert(a.gain == stage + 1 && !a.low_count);
    }
    for (unsigned n = 0; n < 12; ++n) adc_pga_observe(&a, 47000);
    assert(a.gain == 3 && !a.low_count && !b.gain);
    assert(adc_pga_publishable(&a, 47000));
    adc_pga_observe(&b, 47000);
    adc_pga_observe(&b, 1677722); /* First code above 20% resets streak. */
    assert(!b.low_count && !b.gain);
    adc_pga_observe(&a, 6710886); /* Last code below 80%. */
    assert(a.gain == 3 && adc_pga_publishable(&a, 6710886));
    adc_pga_observe(&a, -6710887);
    assert(a.gain == 2 && !a.near_full && !adc_pga_publishable(&a, -6710887));
    adc_pga_observe(&a, 7969177); /* Last code below 95%. */
    assert(a.gain == 1 && !a.near_full);
    adc_pga_observe(&a, -7969178);
    assert(!a.gain && a.near_full && !a.low_count);
    adc_pga_observe(&a, -8388608);
    assert(!a.gain && !adc_pga_publishable(&a, -8388608));
    adc_pga_observe(&a, 8388607);
    assert(!a.gain && a.near_full);
    adc_pga_observe(&a, 6710887);
    assert(!a.gain && !a.near_full && !adc_pga_publishable(&a, 6710887));
    adc_pga_observe(&a, 4194304);
    assert(!a.gain && adc_pga_publishable(&a, 4194304));
    assert(!adc_pga_publishable(&a, 0));
    return 0;
}

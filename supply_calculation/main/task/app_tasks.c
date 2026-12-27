#include <stdio.h>

#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

#include "INA219.h"

#include "app_tasks.h"

// =====================================================
// External Variables
// =====================================================
extern ina219_t ina219;
extern esp_err_t ret;

// =====================================================
// INA219 Read Task
// =====================================================
void ina219_task(void *arg)
{
    ina219_data_t data;
    double offset = *(double *)arg;
    while (1)
    {
        ret = ina219_get_current(
                &ina219,
                &data.I);

        if (ret != ESP_OK)
        {
            printf("Read current failed: %s\n",
                   esp_err_to_name(ret));

            vTaskDelay(pdMS_TO_TICKS(1000));
            continue;
        }
        ret = ina219_get_power(
                &ina219,
                &data.P);

        if (ret != ESP_OK)
        {
            printf("Read power failed: %s\n",
                   esp_err_to_name(ret));

            vTaskDelay(pdMS_TO_TICKS(1000));
            continue;
        }


        printf("Current = %.4f A\t",
               data.I - offset);
        printf("Power   = %.4f W\t",
               data.P);
        printf("Offset = %.4f A\n",
               offset);

        vTaskDelay(pdMS_TO_TICKS(500));
    }
}

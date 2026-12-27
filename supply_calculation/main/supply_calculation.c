#include <stdio.h>
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

#include "driver/i2c_master.h"
#include "INA219.h"
#include "app_tasks.h"

#define I2C_SCL_IO         22
#define I2C_SDA_IO         21
#define I2C_FREQ_HZ        100000

#define OFFSET_CALIB_TIME_MS    10000   // Total sampling time
#define OFFSET_CALIB_PERIOD_MS  50      // Delay between two samples

ina219_t ina219;
esp_err_t ret;
i2c_master_bus_handle_t bus_handle;

double offset = 0.0;

void init(void);
static void i2c_scan(void);
void app_main(void)
{
    init();

        // Offset calibration: average the current over 10 s (no load connected)
        double sum = 0.0;
        int samples = 0;

        printf("Offset calibration: keep the load disconnected for %d s...\n",
            OFFSET_CALIB_TIME_MS / 1000);
        TickType_t start = xTaskGetTickCount();
        while ((xTaskGetTickCount() - start) < pdMS_TO_TICKS(OFFSET_CALIB_TIME_MS))
        {
            float current;
            ret = ina219_get_current(&ina219, &current);
            if (ret == ESP_OK)
            {
                sum += current;
                samples++;
            }
            vTaskDelay(pdMS_TO_TICKS(OFFSET_CALIB_PERIOD_MS));
        }

        if (samples > 0)
        {
            offset = sum / samples;
            printf("Offset calibration: offset = %.6f A (%d samples)\n",
                offset, samples);
        }
        else
        {
            printf("Offset calibration failed, offset = 0: %s\n",
                esp_err_to_name(ret));
        }

        // Create Task
        xTaskCreate(ina219_task, "ina219_task", 4096, &offset, 5, NULL);
        while (1)
        {
            vTaskDelay(pdMS_TO_TICKS(1000));
        }
    
}



// Probe every valid 7-bit address and print the devices that answer
static void i2c_scan(void)
{
    int found = 0;

    printf("I2C scan: SDA=GPIO%d, SCL=GPIO%d\n", I2C_SDA_IO, I2C_SCL_IO);
    for (uint16_t addr = 0x08; addr <= 0x77; addr++)
    {
        esp_err_t err = i2c_master_probe(bus_handle, addr, 50);
        if (err == ESP_OK)
        {
            printf("I2C scan: found device at 0x%02X\n", addr);
            found++;
        }
        else if (err != ESP_ERR_NOT_FOUND)
        {
            // Not a plain "no answer": the bus itself is not working
            printf("I2C scan: bus error at 0x%02X: %s\n",
                addr, esp_err_to_name(err));
            return;
        }
    }
    printf("I2C scan: done, %d device(s) found\n", found);
}

void init(void)
{
    i2c_master_bus_config_t i2c_bus_config = {
        .clk_source                   = I2C_CLK_SRC_DEFAULT,
        .i2c_port                     = I2C_NUM_0,
        .scl_io_num                   = I2C_SCL_IO,
        .sda_io_num                   = I2C_SDA_IO,
        .glitch_ignore_cnt            = 7,
        .flags.enable_internal_pullup = true,
    };
    ret = i2c_new_master_bus(&i2c_bus_config, &bus_handle);
    if (ret != ESP_OK)
    {
        printf("I2C bus init failed: %s\n",
            esp_err_to_name(ret));
        return;
    }
    printf("I2C bus init success\n");
    i2c_scan();
    // =========================
    // INA219 Init
    // =========================
    ret = ina219_init(&ina219, bus_handle, INA219_I2C_ADDR);
    if (ret != ESP_OK)
    {
        printf("INA219 init failed: %s\n",
            esp_err_to_name(ret));
        return;
    }
    printf("INA219 init success\n");
}
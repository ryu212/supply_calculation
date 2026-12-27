#ifndef APP_TASKS_H
#define APP_TASKS_H

typedef struct
{
    float I;
    float P;

} ina219_data_t;

// Task
void ina219_task(void *arg);

#endif
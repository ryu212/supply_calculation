idf_component_register(SRCS "supply_calculation.c"
                            "Driver/INA219.c"
                            "task/app_tasks.c"
                       INCLUDE_DIRS "." 
                                    "Driver" 
                                    "task")
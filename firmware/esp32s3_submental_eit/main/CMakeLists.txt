idf_component_register(
    SRCS "submental_eit_node.c"
    INCLUDE_DIRS "."
    REQUIRES driver esp_timer esp_adc
)

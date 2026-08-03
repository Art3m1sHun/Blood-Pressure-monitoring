CC     = gcc
CFLAGS = -Wall -Wextra -pthread -Iinclude
OUTDIR = bin
OBJDIR = obj

GATEWAY_SRC = src/gateway/main.c  \
              src/common/util.c   \
              src/database.c      \
              src/log.c           \
              src/sensor_list.c

SENSOR_SRC  = src/sensor/read_sensor.c \
              src/common/util.c

GATEWAY_OBJ = $(patsubst src/%.c,$(OBJDIR)/%.o,$(GATEWAY_SRC))
SENSOR_OBJ  = $(patsubst src/%.c,$(OBJDIR)/%.o,$(SENSOR_SRC))

GATEWAY = $(OUTDIR)/gateway
SENSOR  = $(OUTDIR)/sensor

.PHONY: all clean stop

all: $(GATEWAY) $(SENSOR)

$(GATEWAY): $(GATEWAY_OBJ)
	@mkdir -p $(OUTDIR)
	$(CC) $(CFLAGS) -o $@ $^ -lsqlite3

$(SENSOR): $(SENSOR_OBJ)
	@mkdir -p $(OUTDIR)
	$(CC) $(CFLAGS) -o $@ $^

$(OBJDIR)/%.o: src/%.c
	@mkdir -p $(dir $@)
	$(CC) $(CFLAGS) -MMD -MP -c $< -o $@

-include $(GATEWAY_OBJ:.o=.d)
-include $(SENSOR_OBJ:.o=.d)

stop:
	-pkill -x gateway
	-pkill -x sensor

clean:
	rm -rf $(OBJDIR) $(OUTDIR)
	rm -f gateway.log FIFO-log

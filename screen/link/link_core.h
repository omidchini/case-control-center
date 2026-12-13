/* The screen link's parts that need no Linux: line format, command parsing, the outgoing queue and the readers for
 * the kernel's text files. Kept apart so the tests run on Windows. */
#ifndef LINK_CORE_H
#define LINK_CORE_H

#include <stddef.h>

#define LINE_MAX_BYTES 512
#define QUEUE_BYTES (64 * 1024)

typedef struct {
    char bytes[QUEUE_BYTES];
    size_t start;
    size_t length;
    unsigned long dropped;
} Queue;

typedef enum {
    COMMAND_NONE, COMMAND_LOG_ON, COMMAND_LOG_OFF, COMMAND_PING, COMMAND_PUT, COMMAND_DATA, COMMAND_END,
    COMMAND_READ, COMMAND_RUN, COMMAND_RESTART, COMMAND_FORGET, COMMAND_SHOW, COMMAND_DIALS_ON, COMMAND_DIALS_OFF,
    COMMAND_UNKNOWN
} Command;

#define NAME_MAX_BYTES 64
#define UPDATE_MAX_BYTES (4UL * 1024 * 1024)
#define SHA256_HEX_BYTES 65

typedef struct {
    unsigned int state[8];
    unsigned long long length;
    unsigned char block[64];
    size_t used;
} Sha256;

typedef struct {
    char name[NAME_MAX_BYTES];
    unsigned long size;
    char sha256[SHA256_HEX_BYTES];
} Put;

typedef struct {
    unsigned long long busy;
    unsigned long long total;
} CpuTimes;

size_t format_line(char *out, size_t size, const char *kind, double uptime, const char *text);
Command parse_command(const char *line, const char **argument);
int parse_put(const char *argument, Put *put);
int is_update_name(const char *name);

void sha256_init(Sha256 *sha);
void sha256_add(Sha256 *sha, const void *bytes, size_t length);
void sha256_hex(Sha256 *sha, char hex[SHA256_HEX_BYTES]);

size_t base64_encode(const unsigned char *bytes, size_t length, char *out);
long base64_decode(const char *text, unsigned char *out, size_t size);
int is_picture_line(const char *message);
int is_decoder_line(const char *message);
int parse_kmsg(const char *record, size_t length, char *message, size_t size, double *seconds);
long meminfo_kb(const char *meminfo, const char *key);
long status_kb(const char *status, const char *key);
int cpu_times(const char *stat, int core, CpuTimes *times);
int cpu_percent(const CpuTimes *before, const CpuTimes *after);

void queue_init(Queue *queue);
int queue_push(Queue *queue, const char *line, size_t length);
size_t queue_peek(const Queue *queue, const char **bytes);
void queue_take(Queue *queue, size_t count);

#endif

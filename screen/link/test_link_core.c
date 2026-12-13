/* Tests for link_core.c; built for Windows and run by tools\build_screen.py. */
#include "link_core.h"

#include <stdio.h>
#include <string.h>

static int failures;

#define CHECK(condition)                                                     \
    do {                                                                     \
        if (!(condition)) {                                                  \
            printf("FAIL %s:%d: %s\n", __FILE__, __LINE__, #condition);      \
            failures++;                                                      \
        }                                                                    \
    } while (0)

static void test_format_line(void)
{
    char out[64];
    size_t length = format_line(out, sizeof out, "MEM", 12.345, "a\tb\nc");
    CHECK(strcmp(out, "MEM\t12.35\ta b c\n") == 0);
    CHECK(length == strlen(out));

    char small[16];
    length = format_line(small, sizeof small, "KMSG", 1.0, "a long kernel message");
    CHECK(length == strlen(small));
    CHECK(small[length - 1] == '\n');
    CHECK(format_line(small, 8, "KMSG", 100000.0, "x") == 0);
}

static void test_parse_command(void)
{
    const char *argument = NULL;
    CHECK(parse_command("LOG on", &argument) == COMMAND_LOG_ON);
    CHECK(parse_command("LOG off\r\n", &argument) == COMMAND_LOG_OFF);
    CHECK(parse_command("PING", &argument) == COMMAND_PING);
    CHECK(parse_command("", &argument) == COMMAND_NONE);
    CHECK(parse_command("\r", &argument) == COMMAND_NONE);
    CHECK(parse_command("LOG maybe", &argument) == COMMAND_UNKNOWN);
    CHECK(parse_command("LOG onward", &argument) == COMMAND_UNKNOWN);
    CHECK(parse_command("RESTART", &argument) == COMMAND_RESTART);
    CHECK(parse_command("FORGET", &argument) == COMMAND_FORGET);
    CHECK(parse_command("END", &argument) == COMMAND_END);
    CHECK(parse_command("READ /data/mem.log", &argument) == COMMAND_READ && strcmp(argument, "/data/mem.log") == 0);
    CHECK(parse_command("RUN dmesg | tail", &argument) == COMMAND_RUN && strcmp(argument, "dmesg | tail") == 0);
    CHECK(parse_command("DATA aGk=", &argument) == COMMAND_DATA && strcmp(argument, "aGk=") == 0);
    CHECK(parse_command("READ", &argument) == COMMAND_UNKNOWN);
    CHECK(parse_command("READY", &argument) == COMMAND_UNKNOWN);
    CHECK(parse_command("SHOW T 24 38 50 SemiBold lm ffffffff 00:26", &argument) == COMMAND_SHOW &&
          strcmp(argument, "T 24 38 50 SemiBold lm ffffffff 00:26") == 0);
    CHECK(parse_command("SHOW", &argument) == COMMAND_UNKNOWN);
    CHECK(parse_command("DIALS on", &argument) == COMMAND_DIALS_ON);
    CHECK(parse_command("DIALS off", &argument) == COMMAND_DIALS_OFF);
    CHECK(parse_command("DIALS maybe", &argument) == COMMAND_UNKNOWN);
}

static void test_parse_put(void)
{
    Put put;
    const char *sha = "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad";
    char line[160];
    snprintf(line, sizeof line, "caselink 12324 %s", sha);
    CHECK(parse_put(line, &put));
    CHECK(strcmp(put.name, "caselink") == 0 && put.size == 12324 && strcmp(put.sha256, sha) == 0);
    snprintf(line, sizeof line, "../etc/passwd 10 %s", sha);
    CHECK(!parse_put(line, &put));
    CHECK(!parse_put("caselink 10 abc", &put));
    snprintf(line, sizeof line, "caselink -1 %s", sha);
    CHECK(!parse_put(line, &put));
    snprintf(line, sizeof line, "caselink 99999999 %s", sha);
    CHECK(!parse_put(line, &put));
    CHECK(is_update_name("caselink") && is_update_name("show-pictures_2.bin"));
    CHECK(!is_update_name("") && !is_update_name(".") && !is_update_name("..") && !is_update_name("a/b"));
    CHECK(!is_update_name("tries"));
}

static void test_sha256(void)
{
    char hex[SHA256_HEX_BYTES];
    Sha256 sha;
    sha256_init(&sha);
    sha256_hex(&sha, hex);
    CHECK(strcmp(hex, "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855") == 0);
    sha256_init(&sha);
    sha256_add(&sha, "a", 1);
    sha256_add(&sha, "bc", 2);
    sha256_hex(&sha, hex);
    CHECK(strcmp(hex, "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad") == 0);
    const char *long_text = "abcdbcdecdefdefgefghfghighijhijkijkljklmklmnlmnomnopnopq";
    sha256_init(&sha);
    sha256_add(&sha, long_text, strlen(long_text));
    sha256_hex(&sha, hex);
    CHECK(strcmp(hex, "248d6a61d20638b8e5c026930c3e6039a33ce45964ff2167f6ecedd419db06c1") == 0);
    static char million[1000000];
    memset(million, 'a', sizeof million);
    sha256_init(&sha);
    for (size_t at = 0; at < sizeof million; at += 777)
        sha256_add(&sha, million + at, sizeof million - at < 777 ? sizeof million - at : 777);
    sha256_hex(&sha, hex);
    CHECK(strcmp(hex, "cdc76e5c9914fb9281a1c7e284d73e67f1809a48a497200e046d39ccc7112cd0") == 0);
}

static void test_base64(void)
{
    char text[16];
    CHECK(base64_encode((const unsigned char *)"hi", 2, text) == 4 && strcmp(text, "aGk=") == 0);
    CHECK(base64_encode((const unsigned char *)"abc", 3, text) == 4 && strcmp(text, "YWJj") == 0);
    CHECK(base64_encode((const unsigned char *)"a", 1, text) == 4 && strcmp(text, "YQ==") == 0);
    unsigned char bytes[16];
    CHECK(base64_decode("aGk=", bytes, sizeof bytes) == 2 && memcmp(bytes, "hi", 2) == 0);
    CHECK(base64_decode("YWJj\r", bytes, sizeof bytes) == 3 && memcmp(bytes, "abc", 3) == 0);
    CHECK(base64_decode("YQ==", bytes, sizeof bytes) == 1 && bytes[0] == 'a');
    CHECK(base64_decode("Y$==", bytes, sizeof bytes) == -1);
    CHECK(base64_decode("YWJ", bytes, sizeof bytes) == -1);
    CHECK(base64_decode("YWJjYWJj", bytes, 4) == -1);
    unsigned char all[256], back[256];
    char wide[400];
    for (int i = 0; i < 256; i++)
        all[i] = (unsigned char)i;
    base64_encode(all, sizeof all, wide);
    CHECK(base64_decode(wide, back, sizeof back) == 256 && memcmp(all, back, 256) == 0);
}

static void test_parse_kmsg(void)
{
    const char *record = "3,1234,2175123456,-;Out of memory: Killed process 1572 (showJPG)\n SUBSYSTEM=x\n";
    char message[128];
    double seconds = 0;
    CHECK(parse_kmsg(record, strlen(record), message, sizeof message, &seconds));
    CHECK(strcmp(message, "Out of memory: Killed process 1572 (showJPG)") == 0);
    CHECK(seconds > 2175.12 && seconds < 2175.13);

    char tiny[8];
    CHECK(parse_kmsg(record, strlen(record), tiny, sizeof tiny, &seconds));
    CHECK(strcmp(tiny, "Out of ") == 0);
    CHECK(!parse_kmsg("garbage", 7, message, sizeof message, &seconds));
    CHECK(!parse_kmsg("6;no fields", 11, message, sizeof message, &seconds));
}

static void test_picture_lines(void)
{
    CHECK(is_picture_line("urx:2817|2817(40769)fps:20"));
    CHECK(is_picture_line("[udisp] urx:512|512(0)fps:1"));
    CHECK(!is_picture_line("Out of memory: Killed process 1572 (showJPG)"));
    CHECK(!is_picture_line("ur x:"));
    CHECK(is_decoder_line("VE: VE real_freq=576000000\n"));
    CHECK(!is_decoder_line("VE: install end!!!\n"));
    CHECK(!is_decoder_line("Out of memory: Killed process 1572 (showJPG)"));
}

static void test_meminfo_and_status(void)
{
    const char *meminfo = "MemTotal:         115196 kB\nMemFree:           20000 kB\nMemAvailable:      66000 kB\n";
    CHECK(meminfo_kb(meminfo, "MemTotal") == 115196);
    CHECK(meminfo_kb(meminfo, "MemAvailable") == 66000);
    CHECK(meminfo_kb(meminfo, "Mem") == -1);
    CHECK(meminfo_kb(meminfo, "Shmem") == -1);
    const char *status = "Name:\tshowJPG\nVmRSS:\t   65684 kB\n";
    CHECK(status_kb(status, "VmRSS") == 65684);
}

static void test_cpu(void)
{
    const char *before = "cpu  10 0 10 80 0 0 0 0\ncpu0 5 0 5 40 0 0 0 0\ncpu1 5 0 5 40 0 0 0 0\n";
    const char *after = "cpu  60 0 10 130 0 0 0 0\ncpu0 55 0 5 40 0 0 0 0\ncpu1 5 0 5 60 30 0 0 0\n";
    CpuTimes a, b;
    CHECK(cpu_times(before, 0, &a) && cpu_times(after, 0, &b));
    CHECK(cpu_percent(&a, &b) == 100);
    CHECK(cpu_times(before, 1, &a) && cpu_times(after, 1, &b));
    CHECK(cpu_percent(&a, &b) == 0);
    CHECK(!cpu_times(before, 2, &a));
    CHECK(cpu_percent(&b, &b) == 0);
}

static void test_queue(void)
{
    static Queue queue;
    queue_init(&queue);
    const char *bytes;
    CHECK(queue_peek(&queue, &bytes) == 0);
    CHECK(queue_push(&queue, "abc\n", 4));
    CHECK(queue_peek(&queue, &bytes) == 4 && memcmp(bytes, "abc\n", 4) == 0);
    queue_take(&queue, 4);

    char line[1000];
    memset(line, 'x', sizeof line);
    int pushed = 0;
    while (queue_push(&queue, line, sizeof line))
        pushed++;
    CHECK(pushed == QUEUE_BYTES / 1000);
    CHECK(queue.dropped == 1);

    queue_init(&queue);
    static char filler[QUEUE_BYTES - 6];
    CHECK(queue_push(&queue, filler, sizeof filler));
    queue_take(&queue, sizeof filler);
    CHECK(queue_push(&queue, "wrap-around\n", 12));
    char got[12];
    size_t first = queue_peek(&queue, &bytes);
    CHECK(first == 6);
    memcpy(got, bytes, first);
    queue_take(&queue, first);
    size_t second = queue_peek(&queue, &bytes);
    CHECK(second == 6);
    memcpy(got + first, bytes, second);
    queue_take(&queue, second);
    CHECK(memcmp(got, "wrap-around\n", 12) == 0);
    CHECK(queue.length == 0);
}

int main(void)
{
    test_format_line();
    test_parse_command();
    test_parse_put();
    test_sha256();
    test_base64();
    test_parse_kmsg();
    test_picture_lines();
    test_meminfo_and_status();
    test_cpu();
    test_queue();
    printf(failures ? "%d FAILED\n" : "all link core tests passed\n", failures);
    return failures != 0;
}

/*
 * Checks a new caselink on the screen itself before it replaces the running one: starts it on a pseudo-terminal in
 * place of the serial port, with a scratch folder and a stand-in dial program that echoes its input, then plays the
 * PC's part. Prints one line per step and "all steps passed" or the first step that failed. Takes about 5 s.
 *
 * Usage: check_caselink <caselink to check> <scratch folder>
 */
#define _XOPEN_SOURCE 600
#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

#define STEP_MS 4000

static int terminal;

static long now_ms(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec * 1000 + t.tv_nsec / 1000000;
}

/* Reads lines until one contains both words; returns 1 if it came within STEP_MS. */
static int expect(const char *first, const char *second)
{
    static char pending[8192];
    static size_t used;
    long deadline = now_ms() + STEP_MS;
    for (;;) {
        char *end;
        while ((end = memchr(pending, '\n', used))) {
            *end = '\0';
            int found = strstr(pending, first) && strstr(pending, second);
            size_t line = (size_t)(end - pending) + 1;
            memmove(pending, end + 1, used - line);
            used -= line;
            if (found)
                return 1;
        }
        long left = deadline - now_ms();
        if (left <= 0 || used == sizeof pending)
            return 0;
        struct pollfd wait = {terminal, POLLIN, 0};
        if (poll(&wait, 1, (int)left) <= 0)
            continue;
        ssize_t count = read(terminal, pending + used, sizeof pending - used);
        if (count <= 0)
            return 0;
        used += (size_t)count;
    }
}

static int step(const char *name, const char *sent, const char *first, const char *second)
{
    if (sent && write(terminal, sent, strlen(sent)) != (ssize_t)strlen(sent)) {
        printf("FAILED %s: could not write\n", name);
        return 0;
    }
    int ok = expect(first, second);
    printf("%s %s\n", ok ? "passed" : "FAILED", name);
    return ok;
}

static int write_file(const char *path, const char *text, mode_t mode)
{
    FILE *file = fopen(path, "w");
    if (!file)
        return 0;
    fputs(text, file);
    fclose(file);
    return chmod(path, mode) == 0;
}

int main(int argc, char **argv)
{
    if (argc != 3) {
        puts("usage: check_caselink <caselink to check> <scratch folder>");
        return 2;
    }
    setvbuf(stdout, NULL, _IOLBF, 0);
    char run[256], stand_in[300];
    snprintf(run, sizeof run, "%s/run", argv[2]);
    snprintf(stand_in, sizeof stand_in, "%s/casedials", run);
    mkdir(argv[2], 0755);
    mkdir(run, 0755);
    if (!write_file(stand_in, "#!/bin/sh\nwhile read line; do echo \"got $line\"; done\necho \"input closed\"\n", 0755)) {
        puts("FAILED: cannot write the stand-in dial program");
        return 1;
    }
    terminal = posix_openpt(O_RDWR | O_NOCTTY);
    if (terminal < 0 || grantpt(terminal) || unlockpt(terminal)) {
        puts("FAILED: no pseudo-terminal");
        return 1;
    }
    char port[64];
    snprintf(port, sizeof port, "%s", ptsname(terminal));
    pid_t link = fork();
    if (link == 0) {
        execl(argv[1], argv[1], port, argv[2], "check", (char *)NULL);
        _exit(127);
    }
    int ok = step("starts and says hello", NULL, "HELLO", "from the check") &&
             step("answers a ping", "PING\n", "PONG", "caselink") &&
             step("starts the dial program", "DIALS on\n", "DIALS", "started") &&
             step("passes a shape on", "SHOW T 24 38 50 SemiBold lm ffffffff 00:26\n", "DIALS", "got T 24 38 50") &&
             step("runs a command", "RUN echo hello there\n", "OUT", "hello there") &&
             step("stops the dial program", "DIALS off\n", "DIALS", "ended with status");
    kill(link, SIGKILL);
    waitpid(link, NULL, 0);
    puts(ok ? "all steps passed" : "a step failed");
    return ok ? 0 : 1;
}

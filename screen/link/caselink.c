/* Case control center screen link: runs on the screen, talks to the PC over the USB serial port.
 *
 * Out to the PC, one text line each: kind, tab, seconds since power-on, tab, text.
 *   HELLO  at start: version and logging state
 *   STATE  after each command: logging on or off
 *   MEM    every 10 s: total, available, free, cached, slab and shared memory (kB), showJPG's and this
 *          program's own memory (kB), load of each core (%), the dial program's memory (kB) and the shapes dropped
 *          for it
 *   KMSG   every kernel log line, except the picture driver's line per picture ("urx:", which this card's driver does
 *          not print) and the video decoder's clock line, which comes several times a second while pictures run
 *   PROC   when showJPG starts or disappears, and when it is paused or resumed
 *   DROP   lines lost because the PC did not read them in time
 *   PONG   answer to PING
 *   PUT    result of a file sent by the PC
 *   FILE   a file the PC asked for: "begin <path>", "data <base64>" lines, "end <path> <sha256>"
 *   OUT    a line of output of a command the PC asked to run, then "RUN ended ..." with its exit status
 *   DIALS  the dial program's own output, and when it ends or cannot start
 * In from the PC:
 *   LOG on | LOG off | PING
 *   PUT <name> <bytes> <sha256>, DATA <base64> lines, END: store a new version of one of our programs (caselink, later
 *          the picture program) in <folder>/run; it is used from the next start, see start.sh
 *   READ <path>      send a file, such as a log, without pulling the card
 *   RUN <command>    run a shell command for diagnosis; its output comes back, stopped after 20 s
 *   RESTART          end this program; start.sh starts it again, an updated version if there is one
 *   FORGET           delete all updated versions; the next start uses the card's own again
 *   DIALS on | off   start or stop the screen's own dial program, <folder>/run/casedials, and keep the choice on the
 *          card; it is restarted when it ends, sooner when it ran long, and stops with this program
 *   SHOW <shape>     one line for the dial program (see tools/screen_scene.py), passed on to its standard input;
 *          dropped, and counted in MEM, when it does not keep up
 * The first command from the PC proves the link works both ways and clears <folder>/run/tries, the count start.sh
 * uses to go back to the card's own version after 3 starts that never heard from the PC.
 *
 * Logging (MEM, PROC, KMSG) is a debug function: "LOG off" stops it, and the choice is kept on the card. Each logged
 * line also goes to a copy on the card, so nothing is lost while the PC is not listening. Writes to the serial port
 * never block: lines wait in a 64 KB queue and are dropped, and counted, when it is full.
 *
 * Usage: caselink <serial port> <folder on the card> <which version runs: card or updated>
 */
#include "link_core.h"

#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <termios.h>
#include <unistd.h>

#define VERSION "caselink 5"
#define MEM_EVERY_SECONDS 10
#define CARD_COPY_BYTES (1024 * 1024)
#define CORES 2
#define WATCHED "showJPG"
#define KMSG_RECORD_BYTES 8192
#define COMMAND_LINE_BYTES 640
#define FILE_CHUNK_BYTES 288
#define RUN_SECONDS 20
#define RESTART_STATUS 3
#define DIALS_FIRST_DELAY 5
#define DIALS_LONGEST_DELAY 60
#define DIALS_RAN_LONG 60

static Queue queue;
static int port = -1;
static int logging = 1;
static char state_file[256];
static char card_copy[256];
static char card_copy_old[256];
static CpuTimes cpu_before[CORES];
static int watched_pid;
static int paused_pid;
static const char *folder;
static const char *origin;
static char run_folder[256];
static int heard_from_pc;
static char dials_state_file[256];
static char dials_program[320];
static char dials_backdrop[320];

static struct {
    Put put;
    int fd;
    unsigned long received;
    Sha256 sha;
    char part[320];
} incoming = {.fd = -1};

static struct {
    int fd;
    char path[256];
    Sha256 sha;
} outgoing = {.fd = -1};

typedef struct {
    pid_t pid;
    int fd;
    char line[LINE_MAX_BYTES];
    size_t length;
} Child;

static Child command = {.pid = 0, .fd = -1};
static double command_deadline;

static Child dials = {.pid = 0, .fd = -1};
static struct {
    int wanted;
    int input;
    double started;
    double next_start;
    int delay;
    int missing_told;
    unsigned long dropped;
} dial_program = {.input = -1, .delay = DIALS_FIRST_DELAY};

static double uptime(void)
{
    double seconds = 0;
    FILE *file = fopen("/proc/uptime", "r");
    if (file) {
        if (fscanf(file, "%lf", &seconds) != 1)
            seconds = 0;
        fclose(file);
    }
    return seconds;
}

static size_t read_file(const char *path, char *buffer, size_t size)
{
    int fd = open(path, O_RDONLY);
    if (fd < 0)
        return 0;
    ssize_t length = read(fd, buffer, size - 1);
    close(fd);
    buffer[length > 0 ? length : 0] = '\0';
    return length > 0 ? (size_t)length : 0;
}

static void keep_on_card(const char *line, size_t length)
{
    struct stat info;
    if (stat(card_copy, &info) == 0 && info.st_size > CARD_COPY_BYTES)
        rename(card_copy, card_copy_old);
    int fd = open(card_copy, O_WRONLY | O_CREAT | O_APPEND, 0644);
    if (fd < 0)
        return;
    (void)write(fd, line, length);
    close(fd);
}

static void send_line(const char *kind, const char *text, int logged)
{
    char line[LINE_MAX_BYTES];
    size_t length = format_line(line, sizeof line, kind, uptime(), text);
    if (!length)
        return;
    if (logged)
        keep_on_card(line, length);
    queue_push(&queue, line, length);
}

static void flush_queue(void)
{
    if (queue.dropped) {
        char text[64];
        snprintf(text, sizeof text, "%lu lines lost, the PC did not read them in time", queue.dropped);
        queue.dropped = 0;
        send_line("DROP", text, 1);
    }
    while (queue.length) {
        const char *bytes;
        size_t chunk = queue_peek(&queue, &bytes);
        ssize_t written = write(port, bytes, chunk);
        if (written <= 0)
            return;
        queue_take(&queue, (size_t)written);
    }
}

static void save_switch(const char *path, int on)
{
    FILE *file = fopen(path, "w");
    if (file) {
        fputs(on ? "on\n" : "off\n", file);
        fclose(file);
    }
}

static int load_switch(const char *path, int otherwise)
{
    char text[8];
    if (!read_file(path, text, sizeof text))
        return otherwise;
    return strncmp(text, "on", 2) == 0;
}

static void send_state(const char *kind)
{
    char text[96];
    snprintf(text, sizeof text, "%s from the %s, logging %s", VERSION, origin, logging ? "on" : "off");
    send_line(kind, text, 0);
}

static int find_pid(const char *name)
{
    DIR *proc = opendir("/proc");
    if (!proc)
        return 0;
    int found = 0;
    struct dirent *entry;
    while (!found && (entry = readdir(proc))) {
        int pid = atoi(entry->d_name);
        if (pid <= 0)
            continue;
        char path[64], comm[64];
        snprintf(path, sizeof path, "/proc/%d/comm", pid);
        if (read_file(path, comm, sizeof comm)) {
            comm[strcspn(comm, "\n")] = '\0';
            if (strcmp(comm, name) == 0)
                found = pid;
        }
    }
    closedir(proc);
    return found;
}

static long process_kb(int pid)
{
    char path[64], status[2048];
    if (pid <= 0)
        return -1;
    snprintf(path, sizeof path, "/proc/%d/status", pid);
    return read_file(path, status, sizeof status) ? status_kb(status, "VmRSS") : -1;
}

static void send_memory(void)
{
    char meminfo[4096], stat[2048], text[LINE_MAX_BYTES];
    read_file("/proc/meminfo", meminfo, sizeof meminfo);
    read_file("/proc/stat", stat, sizeof stat);
    int load[CORES];
    for (int core = 0; core < CORES; core++) {
        CpuTimes now = {0, 0};
        cpu_times(stat, core, &now);
        load[core] = cpu_percent(&cpu_before[core], &now);
        cpu_before[core] = now;
    }
    snprintf(text, sizeof text,
             "total %ld available %ld free %ld cached %ld slab %ld shared %ld %s %ld link %ld cores %d %d dials %ld "
             "dropped %lu",
             meminfo_kb(meminfo, "MemTotal"), meminfo_kb(meminfo, "MemAvailable"), meminfo_kb(meminfo, "MemFree"),
             meminfo_kb(meminfo, "Cached"), meminfo_kb(meminfo, "Slab"), meminfo_kb(meminfo, "Shmem"), WATCHED,
             process_kb(watched_pid), process_kb(getpid()), load[0], load[1], process_kb(dials.pid),
             dial_program.dropped);
    dial_program.dropped = 0;
    send_line("MEM", text, 1);
}

static void watch_process(void)
{
    int pid = find_pid(WATCHED);
    if (pid == watched_pid)
        return;
    char text[64];
    if (pid)
        snprintf(text, sizeof text, "%s started, process %d", WATCHED, pid);
    else
        snprintf(text, sizeof text, "%s gone, was process %d", WATCHED, watched_pid);
    watched_pid = pid;
    send_line("PROC", text, 1);
}

static void read_kernel_log(int kmsg)
{
    static char record[KMSG_RECORD_BYTES];
    char message[LINE_MAX_BYTES];
    for (;;) {
        ssize_t length = read(kmsg, record, sizeof record - 1);
        if (length < 0 && errno == EPIPE)
            continue;
        if (length <= 0)
            return;
        double seconds;
        if (!logging || !parse_kmsg(record, (size_t)length, message, sizeof message, &seconds))
            continue;
        if (!is_picture_line(message) && !is_decoder_line(message))
            send_line("KMSG", message, 1);
    }
}

static void reply(const char *kind, const char *format, const char *a, const char *b)
{
    char text[LINE_MAX_BYTES];
    snprintf(text, sizeof text, format, a, b);
    send_line(kind, text, 1);
}

static void put_abandon(const char *why)
{
    if (incoming.fd < 0)
        return;
    close(incoming.fd);
    incoming.fd = -1;
    unlink(incoming.part);
    reply("PUT", "failed %s: %s", incoming.put.name, why);
}

static void put_start(const char *argument)
{
    put_abandon("a new PUT came first");
    if (!parse_put(argument, &incoming.put)) {
        reply("PUT", "failed: %s%s", "not <name> <bytes> <sha256> with a plain name and at most 4 MB", "");
        return;
    }
    mkdir(run_folder, 0755);
    snprintf(incoming.part, sizeof incoming.part, "%s/%s.part", run_folder, incoming.put.name);
    incoming.fd = open(incoming.part, O_WRONLY | O_CREAT | O_TRUNC, 0755);
    if (incoming.fd < 0) {
        reply("PUT", "failed %s: %s", incoming.put.name, strerror(errno));
        return;
    }
    incoming.received = 0;
    sha256_init(&incoming.sha);
}

static void put_data(const char *argument)
{
    unsigned char bytes[COMMAND_LINE_BYTES];
    if (incoming.fd < 0)
        return;
    long length = base64_decode(argument, bytes, sizeof bytes);
    if (length < 0) {
        put_abandon("a DATA line is not base64");
        return;
    }
    incoming.received += (unsigned long)length;
    if (incoming.received > incoming.put.size) {
        put_abandon("more bytes than announced");
        return;
    }
    sha256_add(&incoming.sha, bytes, (size_t)length);
    if (write(incoming.fd, bytes, (size_t)length) != length)
        put_abandon(strerror(errno));
}

static void put_end(void)
{
    char hex[SHA256_HEX_BYTES], target[320];
    if (incoming.fd < 0) {
        reply("PUT", "failed: %s%s", "END without a PUT that is still going", "");
        return;
    }
    if (incoming.received != incoming.put.size) {
        put_abandon("fewer bytes than announced");
        return;
    }
    sha256_hex(&incoming.sha, hex);
    if (strcmp(hex, incoming.put.sha256) != 0) {
        put_abandon("its sha256 differs, the file was damaged on the way");
        return;
    }
    fsync(incoming.fd);
    close(incoming.fd);
    incoming.fd = -1;
    snprintf(target, sizeof target, "%s/%s", run_folder, incoming.put.name);
    if (rename(incoming.part, target) != 0) {
        reply("PUT", "failed %s: %s", incoming.put.name, strerror(errno));
        return;
    }
    sync();
    reply("PUT", "ok %s %s, used from the next start", incoming.put.name, hex);
}

static void read_start(const char *path)
{
    if (outgoing.fd >= 0)
        close(outgoing.fd);
    outgoing.fd = open(path, O_RDONLY | O_NONBLOCK);
    if (outgoing.fd < 0) {
        reply("FILE", "failed %s: %s", path, strerror(errno));
        return;
    }
    snprintf(outgoing.path, sizeof outgoing.path, "%s", path);
    sha256_init(&outgoing.sha);
    reply("FILE", "begin %s%s", outgoing.path, "");
}

static void read_pump(void)
{
    unsigned char bytes[FILE_CHUNK_BYTES];
    char text[LINE_MAX_BYTES];
    while (outgoing.fd >= 0 && QUEUE_BYTES - queue.length > 2 * LINE_MAX_BYTES) {
        ssize_t length = read(outgoing.fd, bytes, sizeof bytes);
        if (length < 0 && errno == EAGAIN)
            return;
        if (length <= 0) {
            char hex[SHA256_HEX_BYTES];
            sha256_hex(&outgoing.sha, hex);
            close(outgoing.fd);
            outgoing.fd = -1;
            reply("FILE", length < 0 ? "failed %s: read error after %s" : "end %s %s", outgoing.path, hex);
            return;
        }
        sha256_add(&outgoing.sha, bytes, (size_t)length);
        memcpy(text, "data ", 5);
        base64_encode(bytes, (size_t)length, text + 5);
        send_line("FILE", text, 0);
    }
}

static pid_t start_child(Child *child, int *input, char *const arguments[])
{
    int output[2], feed[2] = {-1, -1};
    if (pipe(output) != 0)
        return -1;
    if (input && pipe(feed) != 0) {
        close(output[0]);
        close(output[1]);
        return -1;
    }
    pid_t pid = fork();
    if (pid == 0) {
        setsid();
        int in = input ? feed[0] : open("/dev/null", O_RDONLY);
        dup2(in, 0);
        dup2(output[1], 1);
        dup2(output[1], 2);
        for (int fd = 3; fd < 64; fd++)
            close(fd);
        execv(arguments[0], arguments);
        _exit(127);
    }
    close(output[1]);
    if (input)
        close(feed[0]);
    if (pid < 0) {
        close(output[0]);
        if (input)
            close(feed[1]);
        return -1;
    }
    fcntl(output[0], F_SETFL, O_NONBLOCK);
    if (input) {
        fcntl(feed[1], F_SETFL, O_NONBLOCK);
        *input = feed[1];
    }
    child->pid = pid;
    child->fd = output[0];
    child->length = 0;
    return pid;
}

static void flush_child_line(Child *child, const char *kind, int logged)
{
    child->line[child->length] = '\0';
    send_line(kind, child->line, logged);
    child->length = 0;
}

/* Passes on the child's output lines while the queue has room; returns 1 once its output has closed. */
static int read_child(Child *child, const char *kind, int logged)
{
    char bytes[256];
    while (child->fd >= 0 && QUEUE_BYTES - queue.length > 2 * LINE_MAX_BYTES) {
        ssize_t count = read(child->fd, bytes, sizeof bytes);
        if (count < 0 && errno == EAGAIN)
            return 0;
        if (count <= 0) {
            close(child->fd);
            child->fd = -1;
            break;
        }
        for (ssize_t i = 0; i < count; i++) {
            if (bytes[i] == '\n' || child->length == sizeof child->line - 1)
                flush_child_line(child, kind, logged);
            if (bytes[i] != '\n')
                child->line[child->length++] = bytes[i];
        }
    }
    return child->fd < 0;
}

/* Collects a child that has ended; returns its exit status (128 + signal when killed), or -1 while it runs. */
static int collect_child(Child *child, const char *kind, int logged, int wait)
{
    int status;
    if (waitpid(child->pid, &status, wait ? 0 : WNOHANG) != child->pid)
        return -1;
    read_child(child, kind, logged);
    if (child->length)
        flush_child_line(child, kind, logged);
    if (child->fd >= 0)
        close(child->fd);
    child->fd = -1;
    child->pid = 0;
    return WIFEXITED(status) ? WEXITSTATUS(status) : 128 + (WIFSIGNALED(status) ? WTERMSIG(status) : 0);
}

static void run_start(const char *shell_command)
{
    if (command.pid) {
        send_line("RUN", "refused: the last command still runs", 0);
        return;
    }
    char *arguments[] = {"/bin/sh", "-c", (char *)shell_command, NULL};
    if (start_child(&command, NULL, arguments) < 0) {
        send_line("RUN", "refused: could not start a process", 0);
        return;
    }
    command_deadline = uptime() + RUN_SECONDS;
}

static void run_pump(void)
{
    if (!command.pid)
        return;
    int output_closed = read_child(&command, "OUT", 0);
    int timed_out = uptime() > command_deadline;
    if (timed_out)
        kill(-command.pid, SIGKILL);
    if (!output_closed && !timed_out)
        return;
    int status = collect_child(&command, "OUT", 0, timed_out);
    if (status < 0)
        return;
    char text[64];
    if (timed_out)
        snprintf(text, sizeof text, "ended: stopped after %d s", RUN_SECONDS);
    else
        snprintf(text, sizeof text, "ended with status %d", status);
    send_line("RUN", text, 0);
}

static void dials_switch(int on)
{
    dial_program.wanted = on;
    save_switch(dials_state_file, on);
    if (!on && dials.pid) {
        close(dial_program.input);
        dial_program.input = -1;
        kill(-dials.pid, SIGTERM);
    }
    dial_program.next_start = 0;
    dial_program.delay = DIALS_FIRST_DELAY;
    send_line("DIALS", on ? "switched on" : "switched off", 1);
}

static void dials_start(void)
{
    dial_program.next_start = uptime() + DIALS_LONGEST_DELAY;
    if (access(dials_program, X_OK) != 0) {
        if (!dial_program.missing_told)
            reply("DIALS", "cannot start: no program at %s%s", dials_program, "");
        dial_program.missing_told = 1;
        return;
    }
    dial_program.missing_told = 0;
    char *arguments[] = {dials_program, dials_backdrop, NULL};
    if (start_child(&dials, &dial_program.input, arguments) < 0) {
        send_line("DIALS", "cannot start: no process", 1);
        return;
    }
    dial_program.started = uptime();
    send_line("DIALS", "started", 1);
}

static void dials_pump(void)
{
    if (!dials.pid) {
        if (dial_program.wanted && uptime() >= dial_program.next_start)
            dials_start();
        return;
    }
    read_child(&dials, "DIALS", 1);
    int status = collect_child(&dials, "DIALS", 1, 0);
    if (status < 0)
        return;
    if (dial_program.input >= 0)
        close(dial_program.input);
    dial_program.input = -1;
    int ran_long = uptime() - dial_program.started >= DIALS_RAN_LONG;
    dial_program.delay = ran_long ? DIALS_FIRST_DELAY : dial_program.delay * 2;
    if (dial_program.delay > DIALS_LONGEST_DELAY)
        dial_program.delay = DIALS_LONGEST_DELAY;
    dial_program.next_start = uptime() + dial_program.delay;
    char text[96];
    snprintf(text, sizeof text, "ended with status %d%s", status, dial_program.wanted ? ", starting again soon" : "");
    send_line("DIALS", text, 1);
}

/* showJPG grows by about 0.5 MB a minute while no pictures come (measured), so it is paused while the dial
 * program runs, which draws over it anyway, and resumed when that ends. The card reboots the screen when showJPG ends
 * or memory runs low; a paused showJPG does neither. */
static void pause_pictures_while_dials_run(void)
{
    int pid = find_pid(WATCHED);
    if (dials.pid && pid && pid != paused_pid) {
        kill(pid, SIGSTOP);
        paused_pid = pid;
        send_line("PROC", WATCHED " paused while the dials run", 1);
    } else if (!dials.pid && paused_pid) {
        if (pid == paused_pid)
            kill(pid, SIGCONT);
        paused_pid = 0;
        send_line("PROC", WATCHED " resumed", 1);
    }
}

static void show(const char *shape)
{
    char line[COMMAND_LINE_BYTES + 1];
    if (dial_program.input < 0)
        return;
    int length = snprintf(line, sizeof line, "%s\n", shape);
    if (length <= 0 || length >= (int)sizeof line || write(dial_program.input, line, (size_t)length) != length)
        dial_program.dropped++;
}

static void forget_updates(void)
{
    DIR *run = opendir(run_folder);
    if (run) {
        struct dirent *entry;
        char path[320];
        while ((entry = readdir(run)))
            if (entry->d_name[0] != '.') {
                snprintf(path, sizeof path, "%s/%s", run_folder, entry->d_name);
                unlink(path);
            }
        closedir(run);
        rmdir(run_folder);
    }
    sync();
    send_line("STATE", "updated versions deleted; the next start uses the card's own", 1);
}

static void restart(void)
{
    send_line("STATE", "restarting", 1);
    for (int tries = 0; queue.length && tries < 20; tries++) {
        flush_queue();
        usleep(50000);
    }
    exit(RESTART_STATUS);
}

static void heard(void)
{
    char tries[320];
    if (heard_from_pc)
        return;
    heard_from_pc = 1;
    snprintf(tries, sizeof tries, "%s/tries", run_folder);
    if (unlink(tries) == 0)
        sync();
}

static void handle(const char *line)
{
    const char *argument;
    Command what = parse_command(line, &argument);
    if (what != COMMAND_NONE && what != COMMAND_UNKNOWN)
        heard();
    switch (what) {
    case COMMAND_LOG_ON:
    case COMMAND_LOG_OFF:
        logging = what == COMMAND_LOG_ON;
        save_switch(state_file, logging);
        send_state("STATE");
        break;
    case COMMAND_PING:
        send_line("PONG", VERSION, 0);
        break;
    case COMMAND_PUT:
        put_start(argument);
        break;
    case COMMAND_DATA:
        put_data(argument);
        break;
    case COMMAND_END:
        put_end();
        break;
    case COMMAND_READ:
        read_start(argument);
        break;
    case COMMAND_RUN:
        run_start(argument);
        break;
    case COMMAND_RESTART:
        restart();
        break;
    case COMMAND_FORGET:
        forget_updates();
        break;
    case COMMAND_SHOW:
        show(argument);
        break;
    case COMMAND_DIALS_ON:
    case COMMAND_DIALS_OFF:
        dials_switch(what == COMMAND_DIALS_ON);
        break;
    case COMMAND_UNKNOWN:
        send_line("STATE", "unknown command", 0);
        break;
    case COMMAND_NONE:
        break;
    }
}

static int read_commands(void)
{
    static char line[COMMAND_LINE_BYTES];
    static size_t length;
    char bytes[512];
    ssize_t count;
    while ((count = read(port, bytes, sizeof bytes)) > 0) {
        for (ssize_t i = 0; i < count; i++) {
            if (bytes[i] == '\r')
                continue;
            if (bytes[i] != '\n') {
                if (length < sizeof line - 1)
                    line[length++] = bytes[i];
                continue;
            }
            line[length] = '\0';
            length = 0;
            handle(line);
        }
    }
    return count == 0 || (count < 0 && errno != EAGAIN && errno != EINTR);
}

static int open_port(const char *path)
{
    int fd = open(path, O_RDWR | O_NOCTTY | O_NONBLOCK);
    if (fd < 0)
        return -1;
    struct termios settings;
    if (tcgetattr(fd, &settings) == 0) {
        cfmakeraw(&settings);
        tcsetattr(fd, TCSANOW, &settings);
    }
    return fd;
}

int main(int argc, char **argv)
{
    if (argc != 4) {
        fprintf(stderr, "usage: caselink <serial port> <folder on the card> <card or updated>\n");
        return 2;
    }
    folder = argv[2];
    origin = argv[3];
    signal(SIGPIPE, SIG_IGN);
    snprintf(run_folder, sizeof run_folder, "%s/run", folder);
    snprintf(state_file, sizeof state_file, "%s/log.conf", argv[2]);
    snprintf(card_copy, sizeof card_copy, "%s/link.log", argv[2]);
    snprintf(card_copy_old, sizeof card_copy_old, "%s/link.log.1", argv[2]);
    snprintf(dials_state_file, sizeof dials_state_file, "%s/dials.conf", folder);
    snprintf(dials_program, sizeof dials_program, "%s/casedials", run_folder);
    snprintf(dials_backdrop, sizeof dials_backdrop, "%s/backdrop.rgb", run_folder);
    queue_init(&queue);
    logging = load_switch(state_file, 1);
    dial_program.wanted = load_switch(dials_state_file, 0);
    port = open_port(argv[1]);
    if (port < 0) {
        perror(argv[1]);
        return 1;
    }
    int kmsg = open("/dev/kmsg", O_RDONLY | O_NONBLOCK);
    int left_paused = find_pid(WATCHED);
    if (left_paused)
        kill(left_paused, SIGCONT);
    send_state("HELLO");
    double next_memory = 0;
    double next_second = 0;
    for (;;) {
        struct pollfd wait[4] = {
            {port, POLLIN, 0}, {kmsg, POLLIN, 0}, {command.fd, POLLIN, 0}, {dials.fd, POLLIN, 0}};
        if (queue.length)
            wait[0].events |= POLLOUT;
        poll(wait, 4, outgoing.fd >= 0 || command.pid ? 100 : 1000);
        int lost = (wait[0].revents & (POLLHUP | POLLERR | POLLNVAL)) != 0;
        if (wait[0].revents & POLLIN)
            lost |= read_commands();
        if (lost) {
            close(port);
            sleep(1);
            port = open_port(argv[1]);
            if (port < 0)
                return 1;
            send_state("HELLO");
        }
        if (kmsg >= 0 && (wait[1].revents & POLLIN))
            read_kernel_log(kmsg);
        read_pump();
        run_pump();
        dials_pump();
        double now = uptime();
        if (now >= next_second) {
            next_second = now + 1;
            pause_pictures_while_dials_run();
            if (logging)
                watch_process();
            if (logging && now >= next_memory) {
                send_memory();
                next_memory = now + MEM_EVERY_SECONDS;
            }
        }
        flush_queue();
    }
}

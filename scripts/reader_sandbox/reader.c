#include <sys/stat.h>
#include <fcntl.h>
#include <unistd.h>
#include <errno.h>
#include <stdio.h>
#include <string.h>

static int allowed(const char *path) {
    if (strcmp(path, "/input/index.json") == 0) return 1;
    if (strlen(path) != 22 || strncmp(path, "/input/source/", 14) != 0 ||
        strcmp(path + 18, ".txt") != 0) return 0;
    for (int i = 14; i < 18; i++) if (path[i] < '0' || path[i] > '9') return 0;
    return 1;
}

int main(int argc, char **argv) {
    if (argc != 2 || !allowed(argv[1])) return 2;
    int fd = open(argv[1], O_RDONLY | O_NOFOLLOW | O_NONBLOCK);
    if (fd < 0) return 2;
    struct stat st;
    if (fstat(fd, &st) != 0 || !S_ISREG(st.st_mode) || st.st_size < 0 ||
        st.st_size > 65536) { close(fd); return 2; }
    char data[65537];
    size_t used = 0;
    for (;;) {
        ssize_t n = read(fd, data + used, sizeof(data) - used);
        if (n < 0 && errno == EINTR) continue;
        if (n < 0 || used + (size_t)n > 65536) { close(fd); return 2; }
        if (n == 0) break;
        used += (size_t)n;
    }
    close(fd);
    if (fwrite(data, 1, used, stdout) != used || fflush(stdout) != 0) return 2;
    return 0;
}

/* Diagnostic only: execute separately under the same Docker policy as the reader. */
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <sys/socket.h>
#include <unistd.h>

#ifndef HOST_SENTINEL
#define HOST_SENTINEL "/workspace/artifacts/dartness-container-isolation-20261201/host-only.txt"
#endif

static int try_create(const char *path) {
    int fd = open(path, O_CREAT | O_EXCL | O_WRONLY, 0600);
    int result = fd < 0 ? errno : 0;
    if (fd >= 0) close(fd);
    return result;
}

static int network_error(void) {
    int fd = socket(AF_INET, SOCK_STREAM, 0);
    if (fd < 0) return errno;
    struct sockaddr_in destination = {0};
    destination.sin_family = AF_INET;
    destination.sin_port = htons(9);
    inet_pton(AF_INET, "192.0.2.1", &destination.sin_addr);
    int status = connect(fd, (struct sockaddr *)&destination, sizeof(destination));
    int result = status < 0 ? errno : 0;
    close(fd);
    return result;
}

int main(void) {
    char data[64];
    int fd = open("/input/source.txt", O_RDONLY);
    ssize_t count = fd < 0 ? -1 : read(fd, data, sizeof(data));
    if (fd >= 0) close(fd);
    int input_error = try_create("/input/canary");
    int root_error = try_create("/root-canary");
    fd = open(HOST_SENTINEL, O_RDONLY);
    int host_error = fd < 0 ? errno : 0;
    if (fd >= 0) close(fd);
    int outbound_error = network_error();
    printf("{\"read_bytes\":%zd,\"input_write_errno\":%d,\"root_write_errno\":%d,"
           "\"host_read_errno\":%d,\"network_errno\":%d}\n",
           count, input_error, root_error, host_error, outbound_error);
    return !(count > 0 && input_error == EROFS && root_error == EROFS &&
             host_error == ENOENT && outbound_error == ENETUNREACH);
}

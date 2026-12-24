/* A stand-in service: listens, keeps client sessions, a worker, files and logs. */
#include <arpa/inet.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/prctl.h>
#include <sys/socket.h>
#include <unistd.h>

int main(int argc, char **argv) {
  int port = argc > 1 ? atoi(argv[1]) : 0;
  setvbuf(stderr, NULL, _IONBF, 0);
  if (port) {
    int one = 1, s = socket(AF_INET, SOCK_STREAM, 0);
    struct sockaddr_in a = {.sin_family = AF_INET, .sin_port = htons(port)};
    setsockopt(s, SOL_SOCKET, SO_REUSEADDR, &one, sizeof one);
    if (bind(s, (void *)&a, sizeof a) || listen(s, 16)) {
      perror("<3>bind failed");
      return 1;
    }
    for (int i = 0; i < 3; i++) {
      int c = socket(AF_INET, SOCK_STREAM, 0);
      a.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
      if (connect(c, (void *)&a, sizeof a) || accept(s, NULL, NULL) < 0) return 1;
    }
  }
  if (open("/etc/hosts", O_RDONLY) < 0) return 1;
  fprintf(stderr, "<6>ready for connections\n");
  for (int i = 0; i < 4; i++) fprintf(stderr, "<4>slow request took over 900 ms\n");
  fprintf(stderr, "<4>connection pool is 80 percent full\n");
  fprintf(stderr, "<3>checkpoint failed: timeout\n");
  fprintf(stderr, "<3>upstream lookup failed\n");
  if (fork() == 0) prctl(PR_SET_PDEATHSIG, 9);
  for (;;) pause();
}

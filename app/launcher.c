/*
 * Deskdoer.app launcher.
 *
 * macOS gives privacy permissions (Calendars, Contacts, Reminders, Automation)
 * to the *app* responsible for a process. This tiny binary is the app's main
 * executable: it starts the Python menu bar app as a child process, so the
 * child's permission requests are made on behalf of Deskdoer.app (whose
 * Info.plist explains why it needs them), not the terminal or editor.
 */
#include <signal.h>
#include <spawn.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/wait.h>

extern char **environ;
static pid_t child = 0;

static void forward(int sig) {
    if (child > 0) kill(child, sig);
}

int main(void) {
    char *argv[] = {DESKDOER_PYTHON, "-m", "deskdoer.menubar", NULL};
    signal(SIGTERM, forward);
    signal(SIGINT, forward);
    if (posix_spawn(&child, DESKDOER_PYTHON, NULL, NULL, argv, environ) != 0) {
        perror("Deskdoer: could not start Python");
        return 1;
    }
    int status = 0;
    while (waitpid(child, &status, 0) < 0) {
    }
    return WIFEXITED(status) ? WEXITSTATUS(status) : 1;
}

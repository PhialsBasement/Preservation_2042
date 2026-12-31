/* Newline-delimited commands, responses terminated by the existing "> "
 * prompt. A malformed or overlong line is discarded in full, never executed
 * as a truncated patch, call, or hosting command.
 */
#define REPL_LINE_MAX 1024

static int SendAll(SOCKET client, const char *data, int len) {
    while (len > 0) {
        int sent = send(client, data, len, 0);
        if (sent <= 0) return 0;
        data += sent;
        len -= sent;
    }
    return 1;
}

static void ReplSession(SOCKET client) {
    const char *banner = "BF2042 debugger REPL\ntype 'help' for commands\n> ";
    if (!SendAll(client, banner, (int)strlen(banner))) return;
    char line[REPL_LINE_MAX], input[256];
    int used = 0, invalid = 0, afterCR = 0;
    for (;;) {
        int got = recv(client, input, sizeof input, 0);
        if (got <= 0) return;
        for (int i = 0; i < got; i++) {
            unsigned char c = (unsigned char)input[i];
            if (c == '\n' && afterCR) { afterCR = 0; continue; }
            afterCR = c == '\r';
            if (c != '\r' && c != '\n') {
                if (c == 0 || used == REPL_LINE_MAX - 1) invalid = 1;
                if (!invalid) line[used++] = (char)c;
                continue;
            }
            line[used] = 0;
            used = 0;
            if (invalid) {
                invalid = 0;
                const char *err = "invalid or overlong command; discarded\n> ";
                if (!SendAll(client, err, (int)strlen(err))) return;
                continue;
            }
            char *command = line;
            while (isspace((unsigned char)*command)) command++;
            size_t len = strlen(command);
            while (len && isspace((unsigned char)command[len - 1])) command[--len] = 0;
            if (!strcmp(command, "quit") || !strcmp(command, "exit")) {
                SendAll(client, "bye\n", 4);
                return;
            }
            Resp response;
            RInit(&response);
            if (!response.buf) {
                SendAll(client, "out of memory\n", 14);
                return;
            }
            Dispatch(command, &response);
            int ok = SendAll(client, response.buf, response.len);
            RFree(&response);
            if (!ok || !SendAll(client, "> ", 2)) return;
        }
    }
}

static DWORD ReplServe(void) {
    char port[16];
    if (CfgGet("BF2042_REPL_PORT", port, sizeof port)) {
        char *end;
        long value = strtol(port, &end, 10);
        if (!*port || *end || value < 1 || value > 65535) {
            PLog("invalid BF2042_REPL_PORT");
            return 1;
        }
        g_replPort = (int)value;
    }
    SOCKET server = socket(AF_INET, SOCK_STREAM, 0);
    if (server == INVALID_SOCKET) return 1;
    struct sockaddr_in address = {0};
    address.sin_family = AF_INET;
    address.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    address.sin_port = htons((unsigned short)g_replPort);
    if (bind(server, (struct sockaddr *)&address, sizeof address) ||
        listen(server, 1)) {
        PLog("REPL listen failed: %d", WSAGetLastError());
        closesocket(server);
        return 1;
    }
    PLog("REPL listening on 127.0.0.1:%d", g_replPort);
    for (;;) {
        SOCKET client = accept(server, NULL, NULL);
        if (client == INVALID_SOCKET) break;
        /* One session at a time: command state has one owner. */
        ReplSession(client);
        closesocket(client);
    }
    closesocket(server);
    return 1;
}

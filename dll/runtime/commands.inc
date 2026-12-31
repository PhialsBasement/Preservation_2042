/* Optional game commands; never part of debugger-only startup. */
static void Run_clientstate(Resp *r, const char *line) { (void)line; CmdClientState(r); }
static void Run_hostlocal(Resp *r, const char *line) { CmdHostLocal(r, line); }
static void Run_adminport(Resp *r, const char *line) { CmdAdminPort(r, line); }
static void Run_webconsole(Resp *r, const char *line) { CmdWebConsole(r, line); }
static void Run_announce(Resp *r, const char *line) { CmdAnnounce(r, line); }
static void Run_serverstate(Resp *r, const char *line) { (void)line; CmdServerState(r); }
static void Run_serverload(Resp *r, const char *line) { (void)line; CmdServerLoad(r); }
static void Run_serverkick(Resp *r, const char *line) { (void)line; CmdServerKick(r); }
static void Run_joinlocal(Resp *r, const char *line) { (void)line; CmdJoinLocal(r); }
static void Run_proxyadd(Resp *r, const char *line) { CmdProxyAdd(r, line); }
static void Run_proxykick(Resp *r, const char *line) { (void)line; CmdProxyKick(r); }
static void Run_proxystat(Resp *r, const char *line) { CmdProxyStat(r, line); }
static void Run_bots(Resp *r, const char *line) { CmdBots(r, line); }
static void Run_keepalive(Resp *r, const char *line) { CmdKeepAlive(r, line); }
static void Run_realnet(Resp *r, const char *line) { (void)line; CmdRealNet(r); }
static void Run_dedicated(Resp *r, const char *line) { CmdDedicated(r, line); }
static void Run_detach(Resp *r, const char *line) { (void)line; CmdDetach(r); }
static void Run_mkserver(Resp *r, const char *line) { CmdMkServer(r, line); }
static void Run_dstate(Resp *r, const char *line) { (void)line; CmdDState(r); }
static void Run_levels(Resp *r, const char *line) { (void)line; CmdLevels(r); }
static void Run_certbypass(Resp *r, const char *line) { (void)line; CmdCertBypass(r); }
static void Run_call(Resp *r, const char *line) { CmdCall(r, line); }
static void Run_svconline2(Resp *r, const char *line) { CmdSvcOnline2(r, line); }
static void Run_gw(Resp *r, const char *line) { CmdGateway(r, line); }
static void Run_mkreq(Resp *r, const char *line) { CmdMakeRequest(r, line); }
static void Run_rpcsend(Resp *r, const char *line) { CmdRpcSend(r, line); }
static void Run_cfgevt(Resp *r, const char *line) { CmdCfgEvt(r, line); }
static void Run_stubinfo(Resp *r, const char *line) { (void)line; CmdStubInfo(r); }
static void Run_svcdial(Resp *r, const char *line) { CmdSvcDial(r, line); }
static void Run_svconline(Resp *r, const char *line) { CmdSvcOnline(r, line); }
static void Run_mkonline(Resp *r, const char *line) { CmdMkOnline(r, line); }
static void Run_rmonline(Resp *r, const char *line) { (void)line; CmdRmOnline(r); }
static void Run_dedihub(Resp *r, const char *line) { CmdDediHub(r, line); }
static void Run_spawninst(Resp *r, const char *line) { CmdSpawnInst(r, line); }
static void Run_console(Resp *r, const char *line) { CmdConsole(r, line); }

static const Command RUNTIME_COMMANDS[] = {
    { "clientstate", "clientstate", Run_clientstate },
    { "hostlocal", "hostlocal [level] [mode] [install|dedicated|retail|noconnect ...]", Run_hostlocal },
    { "adminport", "adminport <port> [pass]", Run_adminport },
    { "webconsole", "webconsole <port>|off", Run_webconsole },
    { "announce", "announce [levelsetup]", Run_announce },
    { "serverstate", "serverstate", Run_serverstate },
    { "serverload", "serverload", Run_serverload },
    { "serverkick", "serverkick", Run_serverkick },
    { "joinlocal", "joinlocal", Run_joinlocal },
    { "proxyadd", "proxyadd [count]", Run_proxyadd },
    { "proxykick", "proxykick", Run_proxykick },
    { "proxystat", "proxystat [count|all|human]", Run_proxystat },
    { "bots", "bots [count|fill|off]", Run_bots },
    { "keepalive", "keepalive [off]", Run_keepalive },
    { "realnet", "realnet", Run_realnet },
    { "dedicated", "dedicated [level] [mode]", Run_dedicated },
    { "detach", "detach", Run_detach },
    { "mkserver", "mkserver [level] [mode] [dedicated]", Run_mkserver },
    { "dstate", "dstate", Run_dstate },
    { "levels", "levels", Run_levels },
    { "certbypass", "certbypass", Run_certbypass },
    { "call", "call <addr> [rcx rdx r8 r9 s5 s6]", Run_call },
    { "svconline2", "svconline2 <ctxbase> | off | info", Run_svconline2 },
    { "gw", "gw [info|arm|all|hexmask|off|reset|rebuild on|rebuild off]", Run_gw },
    { "mkreq", "mkreq <service addr>", Run_mkreq },
    { "rpcsend", "rpcsend <method> [persona nucleus] [category]", Run_rpcsend },
    { "cfgevt", "cfgevt [src <event> | fire]", Run_cfgevt },
    { "stubinfo", "stubinfo", Run_stubinfo },
    { "svcdial", "svcdial [off]", Run_svcdial },
    { "svconline", "svconline [off]", Run_svconline },
    { "mkonline", "mkonline [retryaddr|live]", Run_mkonline },
    { "rmonline", "rmonline", Run_rmonline },
    { "dedihub", "dedihub [arm|name <name>|hub <addr>|go|spawn|kill|restart]", Run_dedihub },
    { "spawninst", "spawninst <name>", Run_spawninst },
    { "console", "console <command>", Run_console },
};

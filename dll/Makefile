CC = x86_64-w64-mingw32-gcc
CFLAGS = -O2 -s -Wall -Wextra
LDFLAGS = -shared -static-libgcc -Wl,--enable-stdcall-fixup

all: dinput8.dll bf2042_repl.dll

dinput8.dll: dllmain.c dinput8.def bf2042_cfg.h bf2042_cores.h bf2042_guard.h bf2042_launcher.h bf2042_launch.h $(wildcard shim/*.inc)
	$(CC) $(CFLAGS) -o $@ dllmain.c dinput8.def $(LDFLAGS)

minimal: minimal/dinput8.dll

minimal/dinput8.dll: dinput8_minimal.c dinput8.def bf2042_guard.h bf2042_launcher.h bf2042_launch.h
	mkdir -p minimal
	$(CC) $(CFLAGS) -o $@ dinput8_minimal.c dinput8.def $(LDFLAGS)

runtime/headless_release_config.h: export_grpc_config.py ../data/client_configs.json
	python3 export_grpc_config.py

REPL_SOURCES = bf2042_repl.c bf2042_cfg.h bf2042_cores.h runtime/headless_release_config.h $(wildcard repl/*.inc runtime/*.inc)

bf2042_repl.dll: $(REPL_SOURCES)
	$(CC) $(CFLAGS) -o $@ bf2042_repl.c $(LDFLAGS) -lws2_32

.PHONY: all minimal clean

clean:
	rm -f dinput8.dll bf2042_repl.dll minimal/dinput8.dll

/*
 * qwen_asr_serve.c - Qwen3-ASR 常駐程式 (2026-12-07，LocalNote)：模型載入一次，一行一個請求。
 *
 * 為什麼要常駐：antirez/qwen-asr 的 qwen_asr 指令每次都重新載入模型；即時稿一片 4–9.5 秒，每片重開行程不划算。
 * 連結 antirez/qwen-asr (MIT) 編好的 .o，只用它的公開 API (qwen_load／qwen_transcribe／qwen_set_force_language／qwen_set_threads)。
 *
 * 協定 (stdin／stdout，一行一筆，UTF-8)：
 *   啟動完成          → 「READY<TAB>載入毫秒」
 *   「WAV 路徑<TAB>語言」 → 「OK<TAB>辨識毫秒<TAB>文字」或「ERR<TAB>原因」
 *     語言＝qwen_asr --list-languages 的名稱 (Chinese、English、Cantonese、Japanese…)；空白＝自動偵測。
 *   空行或 EOF        → 結束
 * 文字裡的換行、Tab 換成空白。模型的其他訊息 (qwen_verbose=0 時幾乎沒有) 走 stderr。
 * 父行程不見了 (服務重啟、高精度稿子行程被中止) 就自己結束：每秒看一次 getppid()，不等手上這一片算完
 * (一片最久幾十秒，會跟下一場錄音搶 CPU 2、3)。
 *
 * 編譯 (在 qwen-asr 目錄，make blas 之後；tools/qwen_asr/setup_qwenasr.sh 會做)：
 *   gcc -O3 -march=native -ffast-math -DUSE_BLAS -DUSE_OPENBLAS -I/usr/include/openblas -o qwen_asr_serve qwen_asr_serve.c \
 *       qwen_asr.o qwen_asr_kernels.o qwen_asr_kernels_generic.o qwen_asr_kernels_neon.o qwen_asr_kernels_avx.o \
 *       qwen_asr_audio.o qwen_asr_encoder.o qwen_asr_decoder.o qwen_asr_tokenizer.o qwen_asr_safetensors.o -lm -lpthread -lopenblas
 * 用法：./qwen_asr_serve <模型目錄> [執行緒數=2]
 */
#include "qwen_asr.h"
#include "qwen_asr_kernels.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

static double now_ms(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec * 1000.0 + ts.tv_nsec / 1e6;
}

static pid_t g_parent;

static void *watch_parent(void *arg) {
    (void)arg;
    for (;;) {
        sleep(1);
        if (getppid() != g_parent) _exit(0);
    }
    return NULL;
}

int main(int argc, char **argv) {
    if (argc < 2) {
        fprintf(stderr, "usage: %s <model_dir> [threads=2]\n", argv[0]);
        return 2;
    }
    g_parent = getppid();
    pthread_t watcher;
    if (pthread_create(&watcher, NULL, watch_parent, NULL) == 0) pthread_detach(watcher);
    int n_threads = argc > 2 ? atoi(argv[2]) : 2;
    if (n_threads <= 0) n_threads = 2;
    qwen_verbose = 0;
    qwen_set_threads(n_threads);
    double t0 = now_ms();
    qwen_ctx_t *ctx = qwen_load(argv[1]);
    if (!ctx) {
        fprintf(stderr, "qwen_load failed: %s\n", argv[1]);
        return 1;
    }
    printf("READY\t%.0f\n", now_ms() - t0);
    fflush(stdout);

    char line[8192];
    char cur_lang[64] = "";
    while (fgets(line, sizeof(line), stdin)) {
        size_t n = strlen(line);
        while (n > 0 && (line[n - 1] == '\n' || line[n - 1] == '\r')) line[--n] = '\0';
        if (n == 0) break;
        char *lang = strchr(line, '\t');
        if (lang) *lang++ = '\0'; else lang = "";
        if (strcmp(lang, cur_lang) != 0) {
            if (strlen(lang) >= sizeof(cur_lang) || qwen_set_force_language(ctx, lang[0] ? lang : NULL) != 0) {
                printf("ERR\tunsupported language: %s\n", lang);
                fflush(stdout);
                continue;
            }
            strcpy(cur_lang, lang);
        }
        double t1 = now_ms();
        char *text = qwen_transcribe(ctx, line);
        double ms = now_ms() - t1;
        if (!text) {
            printf("ERR\ttranscribe failed: %s\n", line);
            fflush(stdout);
            continue;
        }
        for (char *p = text; *p; p++) if (*p == '\n' || *p == '\r' || *p == '\t') *p = ' ';
        printf("OK\t%.0f\t%s\n", ms, text);
        fflush(stdout);
        free(text);
    }
    qwen_free(ctx);
    return 0;
}

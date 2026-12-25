#include <xdl.h>
#include <string.h>

#pragma clang diagnostic push
#pragma clang diagnostic ignored "-Weverything"
#include "xdl.c"
#pragma clang diagnostic pop

#ifdef __cplusplus
extern "C" {
#endif

void *marble_xdl_dsym_prefix(void *handle, const char *symbol, size_t *symbol_size) {
    if (handle == NULL || symbol == NULL) return NULL;
    if (symbol_size != NULL) *symbol_size = 0;

    xdl_t *self = (xdl_t *)handle;
    xdl_ensure_symtab_loaded(self);
    if (self->symtab == NULL) return NULL;

    size_t symbol_len = strlen(symbol);
    for (size_t i = 0; i < self->symtab_cnt; i++) {
        ElfW(Sym) *sym = self->symtab + i;
        if (!XDL_SYMTAB_IS_EXPORT_SYM(sym->st_shndx)) continue;
        if (sym->st_name >= self->strtab_sz) continue;
        const char *cur = self->strtab + sym->st_name;
        if (!xdl_dsym_is_match(cur, symbol, symbol_len) &&
            !xdl_util_starts_with(cur, symbol)) {
            continue;
        }
        return xdl_resolve_symbol_address(self, sym, symbol_size);
    }
    return NULL;
}

#ifdef __cplusplus
}
#endif

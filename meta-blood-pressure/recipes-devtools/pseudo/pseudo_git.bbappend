# pseudo 1.9.12 uses struct mount_attr without declaring it. Build hosts with kernel headers older
# than 5.12, such as Ubuntu 20.04, do not have it either, and the build stops with
# "conflicting types for 'wrap_open_tree_attr'". Only pointers to it are used, so naming it is enough.
do_configure:append() {
    if ! grep -q '^struct mount_attr;' ${S}/pseudo_wrappers.c; then
        sed -i '0,/^#include "pseudo_wrapfuncs.h"/s//struct mount_attr;\n&/' ${S}/pseudo_wrappers.c
        grep -q '^struct mount_attr;' ${S}/pseudo_wrappers.c ||
            bbfatal "pseudo_wrappers.c has changed: check whether this bbappend is still needed"
    fi
}

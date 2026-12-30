FROM gc-share-desktop:27f8aa69
ARG GC_USER
RUN set -eu; echo "$GC_USER" | grep -Ex '[a-z][a-z0-9]{2,23}'; \
    ! getent passwd "$GC_USER" || exit 1; ! getent group "$GC_USER" || exit 1; \
    if [ "$(id -u dockremap 2>/dev/null || true)" = 1000 ]; then usermod -u 12001 dockremap; fi; usermod -l "$GC_USER" -c "$GC_USER" abc; groupmod -n "$GC_USER" abc; \
    sed -i "s/\\<abc\\>/$GC_USER/g" $(grep -Ilw abc /etc/s6-overlay/s6-rc.d/*/run) /custom-cont-init.d/30-user-setup /custom-cont-init.d/40-notice /usr/local/bin/box-claude /usr/local/bin/box-hostrun-setup /usr/local/bin/box-launchers /usr/local/bin/box-update; \
    sed -i "s|grep $GC_USER /etc/passwd|getent passwd $GC_USER|" /etc/s6-overlay/s6-rc.d/init-adduser/run
ENV GC_LOGIN=$GC_USER
COPY --chmod=755 solid /usr/local/bin/alex-solid
RUN sed -i -e 's@WEB=/usr/share/selkies/web-notice@WEB=/usr/share/selkies/web-fixed@' \
    -e 's@^Exec=.*@Exec=/usr/local/bin/alex-solid@' /custom-cont-init.d/40-notice
RUN set -eu; id "$GC_USER"; test "$(id -gn "$GC_USER")" = "$GC_USER"; \
    grep -qw "$GC_USER" /etc/s6-overlay/s6-rc.d/init-adduser/run; \
    grep -q 'Exec=/usr/local/bin/alex-solid' /custom-cont-init.d/40-notice; \
    test -s /usr/share/selkies/web-fixed/index.html; \
    ! grep -q 'id="gc-notice"' /usr/share/selkies/web-fixed/index.html
COPY --chmod=644 project-maps.sh /usr/local/lib/gc-project-maps.sh
RUN sed -i '/^HOST_ALIAS=${HOST_ALIAS:-host}/i . /usr/local/lib/gc-project-maps.sh' /usr/local/bin/hostrun && \
    grep -q '^\. /usr/local/lib/gc-project-maps.sh' /usr/local/bin/hostrun && bash -n /usr/local/bin/hostrun
RUN sed -i '/^map_prefix() {/a\  gc_path_ready "$1" || return 1' /usr/local/bin/hostrun && \
    grep -q '^  gc_path_ready ' /usr/local/bin/hostrun && bash -n /usr/local/bin/hostrun

FROM odap/portal:public-20261020-no-recents AS orig

FROM ghcr.io/berriai/litellm:v1.94.0 AS builder
USER root
COPY --from=orig /usr/share/nginx/html /html
COPY patch_portal.py /tmp/patch_portal.py
RUN python3 /tmp/patch_portal.py

FROM odap/portal:public-20261020-no-recents
# Start from an empty web root so pages the patch deletes are really gone.
USER root
RUN rm -rf /usr/share/nginx/html/*
USER 101
COPY --from=builder --chown=nginx:nginx /html /usr/share/nginx/html

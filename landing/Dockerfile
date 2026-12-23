# Self-contained build context: landing/ (see docker-compose.prod.yml). The pages stay untouched —
# in b/index.html (page A, served at /b/) SIGNUP_URL/LOGIN_URL keep their localhost dev defaults in the
# committed file (see README's "Two sites, two URLs" section) and are only swapped for the real app
# URL here, at image build time, via a build arg. index.html (page B, the home page) already links to
# https://app.easykharcha.com directly.
FROM nginx:1.27-alpine

ARG APP_URL=https://app.easykharcha.com

# The official image turns templates/*.template into conf.d/*.conf at start, filling in ${AB_SPLIT}.
# "off" sends everyone to the home page (B); docker-compose.prod.yml sets the real value.
ENV AB_SPLIT=off
COPY default.conf.template /etc/nginx/templates/default.conf.template
COPY index.html /usr/share/nginx/html/index.html
COPY privacy.html /usr/share/nginx/html/privacy.html
COPY b /usr/share/nginx/html/b
COPY img /usr/share/nginx/html/img
COPY assets /usr/share/nginx/html/assets

# Whichever page still has localhost URLs (A, b/index.html) — and the home page too, which has none, so
# a localhost link added there later is swapped as well.
RUN sed -i "s#http://localhost:8081#${APP_URL}#g" /usr/share/nginx/html/b/index.html /usr/share/nginx/html/index.html

EXPOSE 80

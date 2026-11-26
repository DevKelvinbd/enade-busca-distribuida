# Bibliotecas do navegador são baixadas na construção da imagem e servidas localmente:
# a interface funciona sem acesso à internet durante a demonstração.
FROM node:22-alpine AS libs
WORKDIR /libs
RUN npm install --no-audit --no-fund \
      katex@0.16.11 marked@12.0.2 dompurify@3.1.6 mermaid@10.9.1 chart.js@4.4.4

FROM nginx:1.27-alpine
COPY --from=libs /libs/node_modules/katex/dist            /usr/share/nginx/html/vendor/katex
COPY --from=libs /libs/node_modules/marked/marked.min.js  /usr/share/nginx/html/vendor/marked.min.js
COPY --from=libs /libs/node_modules/dompurify/dist/purify.min.js /usr/share/nginx/html/vendor/purify.min.js
COPY --from=libs /libs/node_modules/mermaid/dist/mermaid.min.js  /usr/share/nginx/html/vendor/mermaid.min.js
COPY --from=libs /libs/node_modules/chart.js/dist/chart.umd.js   /usr/share/nginx/html/vendor/chart.umd.js
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY public /usr/share/nginx/html

# WordPress con WooCommerce adentro, y `wp`, el programa que lo configura desde la terminal.
FROM wordpress:cli-3.0.1-php8.5 AS parts
USER root
# Con la huella: si el archivo de internet cambia, la imagen no se arma.
ADD --checksum=sha256:6070f03b539574e8f74e1fecbe46f310f8319bdc5b75e67f2c080c1f0834b478 \
    https://downloads.wordpress.org/plugin/woocommerce.11.4.1.zip /tmp/woocommerce.zip
RUN mkdir /plugins && unzip -q /tmp/woocommerce.zip -d /plugins

FROM wordpress:7.1.5-php8.5-apache
COPY --from=parts /usr/local/bin/wp /usr/local/bin/wp
# Los dos agregados que trae WordPress de muestra: uno pide una cuenta y el otro no hace nada.
RUN rm -r /usr/src/wordpress/wp-content/plugins/akismet /usr/src/wordpress/wp-content/plugins/hello.php
COPY --from=parts --chown=www-data:www-data /plugins/woocommerce /usr/src/wordpress/wp-content/plugins/woocommerce

<?php
// Deja que la tienda le avise al hub. De fábrica, WordPress no manda nada a un nombre de la red de adentro
// ni a un puerto raro, para que nadie lo use para espiarla. El permiso vale solo para el hub.
// setup.php lo copia a mu-plugins, la carpeta de lo que WordPress prende siempre.

add_filter('http_request_host_is_external', function ($external, $host) {
    return $external || $host === 'hub';
}, 10, 2);

add_filter('http_allowed_safe_ports', function ($ports, $host) {
    return $host === 'hub' ? array(8090) : $ports;
}, 10, 2);

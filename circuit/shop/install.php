<?php
// Instala WordPress. Corre una sola vez, con `php` a secas: todavía no hay nada que `wp` pueda cargar.
// No se usa `wp core install` porque repite en la pantalla la clave que se le da.
define('WP_INSTALLING', true);

function wp_new_blog_notification()
{
    // De fábrica WordPress manda un mail con los datos de la tienda nueva. Acá no.
}

require '/var/www/html/wp-load.php';
require ABSPATH . 'wp-admin/includes/upgrade.php';

// WordPress dice que está instalado antes de crear a quien lo administra: si se cortó ahí, se repite.
function ready()
{
    return is_blog_installed() && user_can(get_user_by('login', 'admin'), 'administrator');
}

if (!ready()) {
    wp_install('Cerro Tacuara', 'admin', 'web@cerrotacuara.test', true, '', getenv('SHOP_ADMIN_PASSWORD'));
}
echo ready() ? "WordPress instalado.\n" : "No pude instalar WordPress.\n";
exit(ready() ? 0 : 1);

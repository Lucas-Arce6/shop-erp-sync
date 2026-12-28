<?php
// Deja la tienda lista: pesos, envío, formas de pago, productos, la clave del hub y los avisos que le manda.
// Corre adentro de la tienda con `wp eval-file`, en cada `start.py`. Se puede repetir: la configuración se
// pone una sola vez, y un producto que ya está no se toca, así que su stock no vuelve al número inicial.

const READY = 'shop_erp_sync_ready';
const NOTICES_URL = 'http://hub:8090/shop/notices'; // la misma está en hub/shop.py
// Los dibujos de circuit/shop/pictures, uno por rubro, y lo que dice de cada uno un lector de pantalla.
const PICTURES = array(
    'tents.png' => 'A green tent in front of two snowy mountains',
    'sleeping.png' => 'A sleeping bag on a mat, under the moon',
    'backpacks.png' => 'A green backpack with a mat rolled on top',
    'cooking.png' => 'A steaming pot on a gas stove',
    'lighting.png' => 'A lantern glowing in the dark',
    'tools.png' => 'A hatchet and a compass',
    'furniture.png' => 'A folding chair with armrests',
    'clothing.png' => 'A hooded jacket',
);

function must($ok, $what)
{
    if (!$ok || is_wp_error($ok)) {
        fwrite(STDERR, "No pude: $what. " . (is_wp_error($ok) ? $ok->get_error_message() : '') . "\n");
        exit(1);
    }
    return $ok;
}

function set_up_shop()
{
    global $wp_rewrite, $wpdb;
    $options = array(
        'timezone_string' => 'America/Argentina/Buenos_Aires',
        'blogdescription' => 'Camping and outdoor gear',
        'default_comment_status' => 'closed',
        // Vende solo acá, en pesos. Sin cálculo de impuestos: el precio ya lleva el IVA adentro.
        'woocommerce_store_address' => 'Av. de los Pioneros 1500',
        'woocommerce_store_city' => 'San Carlos de Bariloche',
        'woocommerce_store_postcode' => '8400',
        'woocommerce_default_country' => 'AR:R',
        'woocommerce_allowed_countries' => 'specific',
        'woocommerce_specific_allowed_countries' => array('AR'),
        'woocommerce_currency' => 'ARS',
        'woocommerce_price_thousand_sep' => '.',
        'woocommerce_price_decimal_sep' => ',',
        'woocommerce_price_num_decimals' => '2',
        'woocommerce_calc_taxes' => 'no',
        'woocommerce_enable_coupons' => 'no',
        'woocommerce_manage_stock' => 'yes',
        'woocommerce_enable_reviews' => 'no',
        // Que atienda, y que diga que es una demostración.
        'woocommerce_coming_soon' => 'no',
        'woocommerce_demo_store' => 'yes',
        'woocommerce_demo_store_notice' =>
            'This is a demo. Cerro Tacuara is a made-up company: nothing here is for sale, and no order will be delivered.',
        // Sin asistentes, ofertas ni estadísticas para los dueños de WooCommerce.
        'woocommerce_onboarding_profile' => array('skipped' => true),
        'woocommerce_task_list_hidden' => 'yes',
        'woocommerce_allow_tracking' => 'no',
        'woocommerce_show_marketplace_suggestions' => 'no',
    );
    foreach ($options as $name => $value) {
        update_option($name, $value);
    }
    $payments = array(
        'cod' => array(
            'title' => 'Cash on delivery',
            'description' => 'Pay when you receive it.',
        ),
        'bacs' => array(
            'title' => 'Bank transfer',
            'description' => 'We send the order once the transfer arrives.',
        ),
    );
    foreach ($payments as $name => $settings) {
        update_option("woocommerce_{$name}_settings", array('enabled' => 'yes') + $settings);
    }
    if (!WC_Shipping_Zones::get_zones()) {
        $wpdb->query('START TRANSACTION'); // una zona sin su precio dejaría a la tienda sin envío
        $zone = new WC_Shipping_Zone();
        $zone->set_zone_name('Argentina');
        $zone->add_location('AR', 'country');
        $zone->save();
        $flat = must($zone->add_shipping_method('flat_rate'), 'crear el envío');
        update_option("woocommerce_flat_rate_{$flat}_settings", array(
            'title' => 'Home delivery',
            'tax_status' => 'none',
            'cost' => '8500.00',
        ));
        $wpdb->query('COMMIT');
    }
    must(wp_update_custom_css_post('body p.woocommerce-store-notice { background: #1f4a3d; color: #fff; }'), 'el color del cartel');
    // Direcciones con nombre: sin esto, la API tampoco atiende en /wp-json/.
    $wp_rewrite->set_permalink_structure('/%postname%/');
    // La portada es la tienda, y se van los textos de ejemplo de WordPress.
    WC_Install::create_pages();
    update_option('show_on_front', 'page');
    update_option('page_on_front', must(wc_get_page_id('shop') > 0 ? wc_get_page_id('shop') : 0, 'la portada'));
    foreach (array(array('hello-world', 'post'), array('sample-page', 'page')) as list($slug, $type)) {
        if ($sample = get_page_by_path($slug, OBJECT, $type)) {
            wp_delete_post($sample->ID, true);
        }
    }
    update_option(READY, 'yes');
}

function category($name)
{
    $found = term_exists($name, 'product_cat');
    $term = $found ?: must(wp_insert_term(ucfirst($name), 'product_cat', array('slug' => $name)), "la categoría $name");
    return (int) $term['term_id'];
}

// El dibujo de un rubro. Se sube una sola vez, y lo comparten todos sus productos.
function picture($category)
{
    if ($found = get_page_by_path("picture-$category", OBJECT, 'attachment')) {
        return $found->ID;
    }
    require_once ABSPATH . 'wp-admin/includes/image.php';
    $name = "$category.png";
    $drawing = must(file_get_contents("/circuit/shop/pictures/$name"), "leer el dibujo de $category");
    $file = wp_upload_bits($name, null, $drawing);
    must(!$file['error'], "guardar el dibujo de $category");
    $id = must(wp_insert_attachment(array(
        'post_name' => "picture-$category",
        'post_title' => ucfirst($category),
        'post_mime_type' => 'image/png',
    ), $file['file'], 0, true), "cargar el dibujo de $category");
    wp_update_attachment_metadata($id, wp_generate_attachment_metadata($id, $file['file']));
    update_post_meta($id, '_wp_attachment_image_alt', PICTURES[$name]);
    return $id;
}

function add_products()
{
    global $wpdb;
    $catalog = json_decode(file_get_contents('/circuit/catalog.json'), true);
    must($catalog, 'leer catalog.json');
    $added = 0;
    $turns = array();
    foreach ($catalog as $item) {
        // En la portada va uno de cada rubro, y vuelta a empezar: si no, serían ocho carpas seguidas.
        $turn = $turns[$item['category']] = ($turns[$item['category']] ?? 0) + 1;
        if (wc_get_product_id_by_sku($item['sku'])) {
            continue;
        }
        // Un producto (y su dibujo) son muchos renglones en la base: que entren todos juntos o ninguno.
        $wpdb->query('START TRANSACTION');
        $product = new WC_Product_Simple();
        $product->set_name($item['name']);
        $product->set_sku($item['sku']);
        $product->set_regular_price($item['price']);
        $product->set_manage_stock(true);
        $product->set_stock_quantity($item['stock']);
        $product->set_category_ids(array(category($item['category'])));
        $product->set_image_id(picture($item['category']));
        $product->set_menu_order($turn);
        must($product->save(), "cargar {$item['sku']}");
        $wpdb->query('COMMIT');
        $added++;
    }
    return $added;
}

function add_hub_key()
{
    global $wpdb;
    $table = $wpdb->prefix . 'woocommerce_api_keys';
    $key = must(getenv('SHOP_API_KEY'), 'leer SHOP_API_KEY');
    $secret = must(getenv('SHOP_API_SECRET'), 'leer SHOP_API_SECRET');
    if ($wpdb->get_var($wpdb->prepare("SELECT key_id FROM $table WHERE consumer_key = %s", wc_api_hash($key)))) {
        return;
    }
    must($wpdb->insert($table, array(
        'user_id' => must(get_user_by('login', 'admin'), 'encontrar a admin')->ID,
        'description' => 'hub',
        'permissions' => 'read_write',
        'consumer_key' => wc_api_hash($key),
        'consumer_secret' => $secret,
        'truncated_key' => substr($key, -7),
    )), 'guardar la clave del hub');
}

// Un aviso por cada cosa que le puede pasar a un pedido. Se dan de alta una sola vez: si una persona pausa uno,
// queda en pausa.
function add_notices()
{
    must(wp_mkdir_p(WPMU_PLUGIN_DIR), 'crear mu-plugins');
    must(copy('/circuit/shop/hub-notices.php', WPMU_PLUGIN_DIR . '/hub-notices.php'), 'copiar el permiso de los avisos');
    $secret = must(getenv('SHOP_HOOK_SECRET'), 'leer SHOP_HOOK_SECRET');
    $made = array();
    foreach (WC_Data_Store::load('webhook')->search_webhooks(array('limit' => -1)) as $id) {
        $notice = wc_get_webhook($id);
        if ($notice->get_delivery_url() !== NOTICES_URL) {
            continue;
        }
        $made[] = $notice->get_topic();
        if ($notice->get_secret() !== $secret) {
            $notice->set_secret($secret);
            $notice->save();
        }
    }
    foreach (array_diff(array('order.created', 'order.updated', 'order.deleted', 'order.restored'), $made) as $topic) {
        $notice = new WC_Webhook();
        $notice->set_name("hub: $topic");
        $notice->set_user_id(must(get_user_by('login', 'admin'), 'encontrar a admin')->ID);
        $notice->set_topic($topic);
        $notice->set_secret($secret);
        $notice->set_delivery_url(NOTICES_URL);
        $notice->set_api_version('wp_api_v3');
        $notice->set_status('active');
        must($notice->save(), "dar de alta el aviso $topic");
    }
}

if (get_option(READY) !== 'yes') {
    set_up_shop();
}
$added = add_products();
add_hub_key();
add_notices();
// Al ponerles nombre a las direcciones, WordPress olvida las páginas propias de WooCommerce (la de gracias
// daba 404), y al elegir la portada guarda la lista así. Borrada acá, al final, la rehace completa solo.
delete_option('rewrite_rules');
echo "Tienda lista: $added productos nuevos.\n";

#!/bin/sh
# El reloj de la tienda. WordPress hace sus tareas cuando alguien la visita: sin visitas, un aviso no sale
# nunca. Acá se lo despierta: cada 5 segundos, los avisos para el hub; cada minuto, lo demás.
# Si una vuelta falla (la tienda se está prendiendo, o su base se cayó), se prueba en la próxima.
wp="php -d memory_limit=512M /usr/local/bin/wp"
turn=0
while true; do
    $wp action-scheduler run --hooks=woocommerce_deliver_webhook_async --force --quiet
    if [ $((turn % 12)) -eq 0 ]; then
        $wp cron event run --due-now --quiet
    fi
    turn=$((turn + 1))
    sleep 5
done

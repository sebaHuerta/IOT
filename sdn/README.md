# Kairós · Demo SDN (Spine & Leaf con microsegmentación)

Prototipo de la red OT propuesta para DYM Cyber, hecho con **Mininet** y **Open vSwitch**.
El script actúa como **controlador SDN**: los switches no aprenden por su cuenta (modo `secure`)
y solo reenvían los flujos OpenFlow 1.3 que el controlador programa. Todo lo no permitido se descarta.

```
        spine1        spine2        <- caminos redundantes
        /  |  \       /  |  \
    leaf1  leaf2  leaf3
      |      |      |
   IoT/OT Servicios Administración
```

| Segmento | Hosts | Política |
|---|---|---|
| IoT/OT | iot1, iot2 (ESP32 de cada banda) | Solo hablan con el broker por MQTT (TCP 1883); aislados entre sí |
| Servicios | broker, backend | Comunicación completa entre ellos |
| Administración | admin | Solo accede al backend (API 5000 e ICMP); no ve a los dispositivos IoT |

## Ejecutar (Linux, como root)
```bash
sudo apt install mininet openvswitch-switch ethtool iputils-ping
sudo python3 sdn_kairos.py          # 10 pruebas de microsegmentación + prueba de redundancia
sudo python3 sdn_kairos.py --cli    # además abre la consola de Mininet
sudo python3 sdn_kairos.py --user   # si el kernel no tiene el módulo openvswitch
```

Resultado esperado: `10/10 pruebas de microsegmentación correctas` y, al simular la caída de spine1,
el controlador reprograma los flujos por spine2 y la comunicación permitida sigue funcionando.

En la consola de Mininet se pueden ver los flujos con `sh ovs-ofctl -O OpenFlow13 dump-flows leaf1`.

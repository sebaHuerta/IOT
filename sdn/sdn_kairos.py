#!/usr/bin/env python3
"""
Kairós · Demo SDN: Spine & Leaf con microsegmentación (Mininet + Open vSwitch)
=============================================================================
Prototipo de la red OT propuesta para DYM Cyber (fase 3 de la hoja de ruta).

Topología
                 spine1            spine2          <- dos spines: caminos redundantes
               /   |   \\         /   |   \\
          leaf1  leaf2  leaf3  (cada leaf conecta con ambos spines)
            |      |      |
         IoT/OT Servicios Administración

  Segmento        Host      IP            Rol
  IoT/OT          iot1      10.0.10.11    ESP32 de la banda01
  IoT/OT          iot2      10.0.10.12    ESP32 de la banda02
  Servicios       broker    10.0.20.21    Broker MQTT (puerto 1883)
  Servicios       backend   10.0.20.22    Backend Flask / API REST (puerto 5000)
  Administración  admin     10.0.30.31    Equipo de operación y mantención

Plano de control: este script actúa como controlador SDN. Los switches están en
modo "secure" (sin aprendizaje propio): solo reenvían lo que el controlador
programa por OpenFlow. Todo lo que no está permitido se descarta.

Políticas de microsegmentación
  P1  IoT/OT -> broker           solo TCP 1883 (MQTT)
  P2  Servicios <-> Servicios    todo (backend se suscribe al broker)
  P3  Administración -> backend  TCP 5000 (dashboard/API) e ICMP
  P4  todo lo demás              DENEGADO (IoT no ve a Administración ni a otros IoT)

Además se demuestra la redundancia: si spine1 cae, el controlador reprograma los
flujos por spine2 sin perder la comunicación.

Uso (Linux con Mininet y Open vSwitch, como root):
    sudo python3 sdn_kairos.py            # pruebas automáticas y resumen
    sudo python3 sdn_kairos.py --cli      # además abre la consola de Mininet
    sudo python3 sdn_kairos.py --user     # si el kernel no tiene el módulo openvswitch
Requisitos: mininet, openvswitch-switch, ethtool, iputils-ping (apt install ...).
"""
import sys
import time

from mininet.log import setLogLevel, info
from mininet.net import Mininet
from mininet.node import OVSSwitch
from mininet.topo import Topo

HOSTS = {  # nombre: (ip, leaf, segmento)
    "iot1": ("10.0.10.11", "leaf1", "IoT/OT"),
    "iot2": ("10.0.10.12", "leaf1", "IoT/OT"),
    "broker": ("10.0.20.21", "leaf2", "Servicios"),
    "backend": ("10.0.20.22", "leaf2", "Servicios"),
    "admin": ("10.0.30.31", "leaf3", "Administración"),
}
LEAVES = ["leaf1", "leaf2", "leaf3"]
SPINES = ["spine1", "spine2"]


class SpineLeaf(Topo):
    def build(self):
        for i, sp in enumerate(SPINES, 1):
            self.addSwitch(sp, dpid=f"{i:016x}")
        for i, lf in enumerate(LEAVES, 1):
            self.addSwitch(lf, dpid=f"{10 + i:016x}")
            for sp in SPINES:
                self.addLink(lf, sp)
        for h, (ip, lf, _) in HOSTS.items():
            self.addHost(h, ip=ip + "/16")
            self.addLink(h, lf)


class ControladorKairos:
    """Programa los flujos OpenFlow de forma centralizada (plano de control)."""

    def __init__(self, net):
        self.net = net

    def puerto(self, a, b):
        """Número de puerto de a que conecta con b."""
        na, nb = self.net.get(a), self.net.get(b)
        for intf in na.intfList():
            if intf.link and (intf.link.intf1.node == nb or intf.link.intf2.node == nb):
                return na.ports[intf]
        raise ValueError(f"sin enlace {a}-{b}")

    def ofctl(self, sw, cmd):
        return self.net.get(sw).cmd(f"ovs-ofctl -O OpenFlow13 {cmd}")

    def flujo(self, sw, match, acciones, prioridad=100):
        self.ofctl(sw, f'add-flow {sw} "priority={prioridad},{match},actions={acciones}"')

    def permitido(self, src, dst):
        """Devuelve la lista de matches L4 permitidos de src hacia dst (P1-P4)."""
        s, d = HOSTS[src][2], HOSTS[dst][2]
        if s == "IoT/OT" and dst == "broker":
            return ["tcp,tp_dst=1883"]                       # P1
        if src == "broker" and d == "IoT/OT":
            return ["tcp,tp_src=1883"]                       # respuesta de P1
        if s == d == "Servicios":
            return ["ip"]                                    # P2
        if s == "Administración" and dst == "backend":
            return ["tcp,tp_dst=5000", "icmp"]               # P3
        if src == "backend" and d == "Administración":
            return ["tcp,tp_src=5000", "icmp"]               # respuesta de P3
        return []                                            # P4: denegado

    def programar(self, spine):
        """Instala todos los flujos usando 'spine' como camino entre leaves."""
        for sw in SPINES + LEAVES:
            self.ofctl(sw, f"del-flows {sw}")
        for src, (ip_s, leaf_s, _) in HOSTS.items():
            for dst, (ip_d, leaf_d, _) in HOSTS.items():
                if src == dst:
                    continue
                reglas = self.permitido(src, dst)
                if not reglas:
                    continue
                # ARP necesario para que las conversaciones permitidas funcionen
                reglas = reglas + ["arp"]
                for regla in reglas:
                    m_ip = f"arp_spa={ip_s},arp_tpa={ip_d}" if regla == "arp" else f"nw_src={ip_s},nw_dst={ip_d}"
                    match = f"{regla},{m_ip}"
                    if leaf_s == leaf_d:
                        self.flujo(leaf_s, match, f"output:{self.puerto(leaf_s, dst)}")
                    else:
                        self.flujo(leaf_s, match, f"output:{self.puerto(leaf_s, spine)}")
                        self.flujo(spine, match, f"output:{self.puerto(spine, leaf_d)}")
                        self.flujo(leaf_d, match, f"output:{self.puerto(leaf_d, dst)}")
        info(f"*** Controlador: flujos programados por {spine}\n")


def prueba_tcp(net, src, dst, puerto):
    """Abre un servidor TCP en dst:puerto y prueba conectarse desde src."""
    h_d, h_s = net.get(dst), net.get(src)
    h_d.cmd(f"python3 -c \"import socket;s=socket.socket();s.setsockopt(1,2,1);s.bind(('',{puerto}));"
            f"s.listen();s.settimeout(4);c,_=s.accept();c.close()\" >/dev/null 2>&1 &")
    time.sleep(0.5)
    r = h_s.cmd(f"python3 -c \"import socket;socket.create_connection(('{HOSTS[dst][0]}',{puerto}),timeout=2)\" "
                f">/dev/null 2>&1; echo rc=$?")
    h_d.cmd("kill %python3 2>/dev/null; wait 2>/dev/null")
    return "rc=0" in r


def prueba_ping(net, src, dst):
    return "1 received" in net.get(src).cmd(f"ping -c1 -W1 {HOSTS[dst][0]}")


def ejecutar_pruebas(net):
    casos = [
        ("P1", "iot1 -> broker MQTT (1883)", lambda: prueba_tcp(net, "iot1", "broker", 1883), True),
        ("P1", "iot2 -> broker MQTT (1883)", lambda: prueba_tcp(net, "iot2", "broker", 1883), True),
        ("P1", "iot1 -> broker otro puerto (22)", lambda: prueba_tcp(net, "iot1", "broker", 22), False),
        ("P2", "backend -> broker MQTT (1883)", lambda: prueba_tcp(net, "backend", "broker", 1883), True),
        ("P3", "admin -> backend API (5000)", lambda: prueba_tcp(net, "admin", "backend", 5000), True),
        ("P3", "admin -> backend ping", lambda: prueba_ping(net, "admin", "backend"), True),
        ("P4", "iot1 -> admin ping", lambda: prueba_ping(net, "iot1", "admin"), False),
        ("P4", "iot1 -> iot2 ping (aislados)", lambda: prueba_ping(net, "iot1", "iot2"), False),
        ("P4", "admin -> iot1 ping", lambda: prueba_ping(net, "admin", "iot1"), False),
        ("P4", "admin -> broker MQTT (1883)", lambda: prueba_tcp(net, "admin", "broker", 1883), False),
    ]
    ok_total = 0
    print(f"\n{'Pol.':<5}{'Prueba':<38}{'Esperado':<11}{'Obtenido':<11}Resultado")
    for pol, nombre, fn, esperado in casos:
        obtenido = fn()
        ok = obtenido == esperado
        ok_total += ok
        print(f"{pol:<5}{nombre:<38}{'permitido' if esperado else 'bloqueado':<11}"
              f"{'permitido' if obtenido else 'bloqueado':<11}{'OK' if ok else 'FALLA'}")
    print(f"--> {ok_total}/{len(casos)} pruebas de microsegmentación correctas\n")
    return ok_total == len(casos)


def main():
    setLogLevel("info")
    datapath = "user" if "--user" in sys.argv else "kernel"
    net = Mininet(topo=SpineLeaf(), controller=None, autoSetMacs=True,
                  switch=lambda name, **kw: OVSSwitch(name, failMode="secure", datapath=datapath,
                                                      protocols="OpenFlow13", **kw))
    net.start()
    for h in HOSTS:  # el datapath en espacio de usuario no calcula checksums por hardware
        net.get(h).cmd(f"ethtool -K {h}-eth0 tx off rx off >/dev/null 2>&1")
    ctl = ControladorKairos(net)
    try:
        ctl.programar("spine1")
        r1 = ejecutar_pruebas(net)

        info("*** Simulando caída de spine1: el controlador reprograma por spine2\n")
        for lf in LEAVES:
            net.configLinkStatus(lf, "spine1", "down")
        ctl.programar("spine2")
        r2 = prueba_tcp(net, "iot1", "broker", 1883) and prueba_tcp(net, "admin", "backend", 5000)
        print(f"Redundancia: con spine1 caído, IoT->broker y admin->backend siguen funcionando: "
              f"{'OK' if r2 else 'FALLA'}\n")
        print(f"Flujos instalados en leaf1 (por spine2): "
              f"{len(ctl.ofctl('leaf1', 'dump-flows leaf1').strip().splitlines()) - 1}")

        if "--cli" in sys.argv:
            from mininet.cli import CLI
            CLI(net)
        sys.exit(0 if (r1 and r2) else 1)
    finally:
        net.stop()


if __name__ == "__main__":
    main()

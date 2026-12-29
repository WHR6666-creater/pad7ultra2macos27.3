"""Jinghu host simulation. No transport, MMIO, firmware or OS driver hooks."""
from __future__ import annotations

from threading import Lock


class Denied(ValueError):
    """The event lacks required evidence or conflicts with a current owner."""


def require(condition, reason):
    if not condition:
        raise Denied(reason)


def dma_capacity(rows):
    """Three exclusive, pre-resolved synthetic leases in two distinct address spaces."""
    require(isinstance(rows, dict) and set(rows) == {"descriptor", "payload", "emi"}, "dma.roles")
    occupied = {"pa": [], "bus": []}
    for role, row in rows.items():
        require(isinstance(row, dict) and set(row) == {"bank", "owner", "lease", "pa", "bus", "size"},
                "dma.fields")
        require(row["bank"] in ("Bank0", "Bank1") and row["owner"] == "wifi"
                and row["lease"] == "exclusive-resolved", "dma.unproven")
        size = row["size"]
        require(type(size) is int and size > 0, "dma.size")
        for space, limit in (("pa", (1 << 64) - 1), ("bus", 1 << 32)):
            lo = row[space]
            require(type(lo) is int and 0 <= lo < lo + size <= limit, "dma.range")
            hi = lo + size
            require(all(hi <= a or b <= lo for a, b in occupied[space]), "dma.alias")
            occupied[space].append((lo, hi))
    return rows["payload"]["size"]


class Radio:
    """One aggregate Wi-Fi client, one BT client, one outstanding DMA transaction.

    Each ready, completion and power acknowledgement must refer to its own ticket.
    A rejected event is side-effect free. Faults retain every lease for inspection.
    """
    PROOFS = {"rail", "clk32k", "pcie", "endpoint", "uart_mode", "dma_translation",
              "wake_wifi", "wake_bt", "sleep_contract"}
    EVENTS = {
        "start": {"client"}, "ready": {"client", "ticket"}, "stop": {"client", "ticket"},
        "reset": {"client", "ticket"}, "submit": {"client", "ticket", "length", "published"},
        "complete": {"client", "ticket", "synchronized"}, "arm": {"client", "ticket"},
        "quiesce": set(), "sleep": {"ticket", "idle", "firmware_owns"},
        "wake": {"client", "ticket"}, "resume": {"ticket", "host_owns", "links_ok"},
        "fault": set(), "timeout": {"ticket"},
    }

    def __init__(self, config):
        require(isinstance(config, dict) and set(config) == {"schema_version", "kind", "board", "device",
                "build", "proofs", "dma"}, "config.fields")
        require(type(config["schema_version"]) is int and config["schema_version"] == 1
                and config["kind"] == "synthetic" and config["board"] == "O80"
                and config["device"] == "jinghu" and config["build"] == "26C62", "config.identity")
        proofs = config["proofs"]
        require(isinstance(proofs, list) and all(isinstance(k, str) and k in self.PROOFS for k in proofs)
                and len(proofs) == len(set(proofs)), "config.proofs")
        self.proofs = frozenset(proofs)
        self.capacity = dma_capacity(config["dma"])
        self._lock = Lock()
        self.phase = "off"
        self.users = {}  # Each active or starting client pins the shared rail and clock.
        self.armed = set()
        self.pending = self.dma = self.cycle = None
        self.serial = 0

    def _ticket(self):
        self.serial += 1
        return self.serial

    def _check(self, *keys):
        require(self.proofs.issuperset(keys), "evidence.missing")

    def snapshot(self):
        with self._lock:
            return {"phase": self.phase, "leases": dict(self.users), "starting": self.pending,
                    "shared_holds": len(self.users), "armed": sorted(self.armed), "dma": self.dma,
                    "cycle": self.cycle, "serial": self.serial}

    def step(self, op, **args):
        with self._lock:
            require(isinstance(op, str) and op in self.EVENTS and set(args) == self.EVENTS[op], "event.fields")
            client, ticket = args.get("client"), args.get("ticket")
            if "client" in args:
                require(client in ("wifi", "bt"), "event.client")
            if "ticket" in args:
                require(type(ticket) is int and ticket > 0, "event.ticket")
            require(self.phase != "quarantined", "fault.latched")
            if op in ("fault", "timeout"):
                if op == "timeout":
                    require(ticket in (self.dma, self.cycle, self.users.get(self.pending)), "stale.ticket")
                self.phase = "quarantined"
                return None
            if op in ("sleep", "wake", "resume"):
                require(ticket == self.cycle, "stale.ticket")
                if op == "sleep":
                    require(self.phase == "quiescing", "sleep.raced")
                    require(args["idle"] is True and args["firmware_owns"] is True, "sleep.unconfirmed")
                    self.phase = "asleep"
                elif op == "wake":
                    require(client in self.armed and self.phase in ("quiescing", "asleep"), "wake.unarmed")
                    self.phase = "waking"  # A wake racing the sleep acknowledgement wins.
                else:
                    require(self.phase == "waking" and args["host_owns"] is True
                            and args["links_ok"] is True, "resume.unconfirmed")
                    self.phase, self.cycle = "active", None
                    self.armed.clear()
                return None
            require(self.phase in ("off", "active"), "power.transition")
            if op == "ready":
                require(self.pending == client and self.users.get(client) == ticket, "stale.ticket")
                self.pending = None
                return None
            require(self.pending is None, "start.busy")
            if op == "complete":
                require(client == "wifi" and self.dma == ticket, "stale.ticket")
                require(args["synchronized"] is True, "dma.not_synchronized")
                self.dma = None
                return None
            require(self.dma is None, "dma.busy")
            if op == "quiesce":
                require(self.users and self.armed == self.users.keys(), "wake.incomplete")
                self._check("sleep_contract")
                self.phase, self.cycle = "quiescing", self._ticket()
                return self.cycle
            if op == "start":
                require(client not in self.users, "start.duplicate")
                self._check("rail", "clk32k")
                if client == "wifi":
                    self._check("pcie", "endpoint", "dma_translation")
                else:
                    require("wifi" in self.users, "bt.standalone_unproven")
                    self._check("uart_mode")
                self.phase, self.pending = "active", client
                self.users[client] = self._ticket()
                return self.users[client]
            require(self.users.get(client) == ticket, "stale.ticket")
            if op == "arm":
                self._check("wake_" + client)
                self.armed.add(client)
            elif op == "submit":
                require(client == "wifi", "dma.wrong_client")
                require(type(args["length"]) is int and 0 < args["length"] <= self.capacity, "dma.length")
                require(args["published"] is True, "dma.not_published")
                self.dma = self._ticket()
                return self.dma
            elif op == "reset":
                require(len(self.users) == 1, "reset.peer_active")
                self.armed.clear()
                self.pending = client
                self.users[client] = self._ticket()
                return self.users[client]
            elif op == "stop":
                require(client == "bt" or "bt" not in self.users, "power.peer_active")
                del self.users[client]
                self.armed.discard(client)
                if not self.users:
                    self.phase = "off"
            return None

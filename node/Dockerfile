# A lab "server": Debian with systemd and sshd, so it behaves like a freshly
# imaged machine (services, timers, journal) instead of a one-process container.
FROM debian:13

# python3 and python3-apt are what Ansible needs on the far end.
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        systemd systemd-sysv dbus openssh-server sudo iproute2 procps \
        python3 python3-apt \
    && rm -rf /var/lib/apt/lists/*

# What the imaging step would leave behind on a new server: one admin
# account, key-only login, passwordless sudo. Ansible does the rest.
# The systemd-journal group lets it read logs without sudo.
RUN useradd --create-home --shell /bin/bash --groups systemd-journal ops \
    && echo 'ops ALL=(ALL) NOPASSWD:ALL' > /etc/sudoers.d/ops \
    && chmod 440 /etc/sudoers.d/ops
COPY --chown=ops:ops --chmod=600 authorized_keys /home/ops/.ssh/authorized_keys
RUN chmod 700 /home/ops/.ssh

# Units that cannot work in a container: there are no kernel modules to load
# and no terminals to log in on. Left alone they show up as failed units and
# hide real failures.
RUN systemctl mask systemd-modules-load.service getty.target getty@.service

# systemd shuts down cleanly on this signal, not on SIGTERM.
STOPSIGNAL SIGRTMIN+3
CMD ["/sbin/init"]

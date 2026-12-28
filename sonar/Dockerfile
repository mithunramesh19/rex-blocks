# syntax=docker/dockerfile:1
# Runs every check on a computer that starts with nothing but Ubuntu, so a tool the README
# forgot to mention shows up as a failure. The README says how to use it.
#
# There's one stage because the checks need the compiler, Git and Rex, so nothing can be left out.
FROM ubuntu:24.04@sha256:541f4bc68ba6724c7bbf055e3f8e9fd1be134f690a5521a22e7904249ed82f09

# Ubuntu removes old package versions, so pinning these would break the build within weeks.
RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates clang curl git lsof procps python3

# Rex's installer can only pick a channel, so apt then moves Rex to the version we tested. If the
# build stops here, that version may be gone from the channel: choose a newer one and check again.
WORKDIR /tmp
RUN curl -fsSLO https://pkgs.superlogical.com/rex/install.sh \
    && sh install.sh --channel preview \
    && apt-get install -y --allow-downgrades rex=1.1.0~preview.4

# Ubuntu's image comes with this ordinary user. Some mistakes only show without root's powers,
# such as failing to delete a folder that tests made read-only.
USER ubuntu
WORKDIR /home/ubuntu
RUN curl -fsSLO https://raw.githubusercontent.com/anomalyco/blood/v0.0.19/tools/install/install.sh \
    && sh install.sh --version 0.0.19
ENV PATH="/home/ubuntu/.blood/bin:$PATH"

COPY --chown=ubuntu:ubuntu . sonar/
WORKDIR sonar
# --release because Blood 0.0.19's default test build can fail to link on a clean Ubuntu.
# These run with the container, not in the build, so Docker can't answer with an old result.
# Printing the versions also stops everything if Rex is missing, as its tests would only be skipped.
CMD ["sh", "-exc", "rex version; blood --version; git --version; blood check; blood test sonar --release; blood build sonar.main -o ./sonar; python3 check_everything.py -v"]

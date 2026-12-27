# Shared by the host scripts. Keep this part readable by macOS Bash 3.2.
check_tools() {
    local engine=${engine:-} command=$1 tool version required package missing='' problem=0 installer='' platform=''
    local version_pattern='([0-9]+)\.([0-9]+)'
    shift
    if [[ $OSTYPE == darwin* ]]; then
        installer='brew install'
    elif [[ -r /etc/os-release ]]; then
        # shellcheck disable=SC1091
        . /etc/os-release
        platform="${ID:-} ${ID_LIKE:-}"
        case $platform in
            *fedora*|*rhel*) installer='dnf install' ;;
            *debian*|*ubuntu*) installer='apt install' ;;
            *arch*) installer='pacman -S' ;;
            *suse*) installer='zypper install' ;;
        esac
    fi
    for tool in bash "$@"; do
        version='' required='' package=$tool
        case $tool in
            bash) version=$BASH_VERSION; required=4.4 ;;
            git) required=2.18 ;;
            podman) required=5.0 ;;
            docker) required=23.0
                case $platform in
                    *debian*|*ubuntu*) package=docker.io ;;
                    *fedora*|*rhel*) package=moby-engine ;;
                esac ;;
            cp|mv|mkdir|mktemp|rm|sleep|df) package=coreutils ;;
            awk) package=gawk ;;
        esac
        if [[ $tool != bash ]] && ! command -v "$tool" >/dev/null; then
            printf 'Missing %s\n' "$tool" >&2
        elif [[ -n $required ]]; then
            if [[ $tool != bash ]]; then
                version=$("$tool" --version 2>/dev/null) || version=unknown
            fi
            if [[ $version =~ $version_pattern ]] &&
               (( BASH_REMATCH[1] > ${required%.*} || (BASH_REMATCH[1] == ${required%.*} && BASH_REMATCH[2] >= ${required#*.}) )); then
                if [[ $command == doctor ]]; then echo "ok  $tool ${BASH_REMATCH[0]}"; fi
                continue
            fi
            echo "Found $tool $version. Need $tool $required or later" >&2
        else
            if [[ $command == doctor ]]; then echo "ok  $tool"; fi
            continue
        fi
        if [[ " $missing " != *" $package "* ]]; then missing="${missing:+$missing }$package"; fi
        problem=1
    done
    if [[ -n $missing ]]; then
        if [[ -n $installer ]]; then
            if [[ $OSTYPE == darwin* && " $missing " == *" docker "* ]]; then
                echo 'Install Docker Desktop with brew install --cask docker' >&2
                missing=${missing/docker/}
            fi
            if [[ -n ${missing// /} ]]; then echo "Install or update with $installer $missing" >&2; fi
        else
            echo "Install $missing from the official sites" >&2
            echo 'https://www.gnu.org/software/bash/  https://git-scm.com/downloads  https://curl.se/download.html' >&2
            echo 'https://podman.io/docs/installation  https://docs.docker.com/get-started/get-docker/' >&2
        fi
        if [[ $OSTYPE == darwin* ]]; then
            echo "Put Homebrew's bin directory first on PATH, then rerun this command" >&2
        fi
    fi
    if [[ $command != import && $command != check ]] && command -v "$engine" >/dev/null; then
        if ! "$engine" info >/dev/null; then
            echo "Cannot reach $engine. Check the service and socket permissions." >&2
            if [[ $engine == podman ]]; then
                echo 'On macOS use podman machine init once, then podman machine start' >&2
            else
                echo 'Start Docker Desktop or the Docker daemon' >&2
            fi
            problem=1
        elif [[ $command == doctor ]]; then echo "ok  $engine service"; fi
        case $command in
            build|test|doctor)
                if [[ $engine == docker ]]; then
                    if [[ ${DOCKER_BUILDKIT:-1} == 0 ]] || ! docker buildx version >/dev/null 2>&1; then
                        echo 'BuildKit required. Unset DOCKER_BUILDKIT and install Docker Buildx' >&2
                        case $installer in
                            'brew install') echo 'brew install --cask docker' >&2 ;;
                            'apt install'|'dnf install') echo "$installer docker-buildx-plugin (Docker repository)" >&2 ;;
                            *) if [[ -n $installer ]]; then echo "$installer docker-buildx" >&2; fi ;;
                        esac
                        echo 'https://docs.docker.com/build/install-buildx/' >&2
                        problem=1
                    elif [[ $command == doctor ]]; then echo 'ok  Docker BuildKit'; fi
                fi ;;
        esac
    fi
    return "$problem"
}

check_space() {
    local command=$1 need_mem=$2 need_disk=$3 memory disk='' used root info host hint failed=0
    host=$(df -Pk . | awk 'END {print int($4/1024)}')
    if [[ $engine == podman ]]; then
        info=$(podman info --format '{{.Host.MemTotal}} {{.Store.GraphRootAllocated}} {{.Store.GraphRootUsed}}')
        read -r memory disk used <<<"$info"
        disk=$(((disk - used) / 1048576))
        hint='Increase the Podman machine limits with podman machine set --memory 12288 --disk-size 60 while it is stopped'
    else
        info=$(docker info --format '{{.MemTotal}} {{.DockerRootDir}}')
        read -r memory root <<<"$info"
        hint='Raise the limits in Docker Desktop Settings under Resources'
        if [[ $OSTYPE == darwin* ]]; then
            # Docker Desktop reports VM memory but omits free disk space from docker info.
            if owned image "${image:?}/cassandra"; then
                disk=$(docker run --pull=never --rm --label "project=${project:?}" --network none --read-only \
                    --entrypoint df "$image/cassandra" -Pk / | awk 'END {if (NR) print int($4/1024)}') || disk=''
            fi
            if [[ -z $disk ]]; then echo "Cannot measure VM disk space before the first build. $hint" >&2; fi
        elif [[ -d $root ]]; then
            disk=$(df -Pk "$root" | awk 'END {print int($4/1024)}')
        fi
    fi
    memory=$((memory / 1048576))
    if [[ $OSTYPE != darwin* ]]; then
        hint='Free space or memory on the container host'
        if command -v free >/dev/null; then
            local available
            available=$(LC_ALL=C free -m | awk '/^Mem:/ {print $7}')
            if [[ $available =~ ^[0-9]+$ && $available -lt $memory ]]; then memory=$available; fi
        fi
    fi
    if (( memory < need_mem )); then
        echo "Short of memory. Need about $need_mem MiB, have $memory MiB. $hint" >&2
        failed=1
    elif [[ $command == doctor ]]; then echo "ok  Memory $memory MiB"; fi
    if (( host < 1024 || ${disk:-$host} < need_disk )); then
        echo "Short of disk space. Need $need_disk MiB in container storage and 1 GiB on the host. $hint" >&2
        failed=1
    elif [[ $command == doctor ]]; then
        echo "ok  Host disk $host MiB free"
        if [[ -n $disk ]]; then echo "ok  Container disk $disk MiB free"; fi
    fi
    return "$failed"
}

#!/usr/bin/env zsh

set -e

main() {
  configure-ansible
  configure-vault-password
  configure-inventory
  configure-extra-vars
  install-roles
  run-play
}

# Concourse mounts this path from the task cache declared in task.yml.
ANSIBLE_CACHE_DIR=${ANSIBLE_CACHE_DIR:-/var/cache/ansible}

configure-ansible() {
  export ANSIBLE_CONFIG="$PLAYBOOK_PATH"/ansible.cfg
  # Keep Galaxy downloads in the cache directory while still finding the
  # roles tracked in the playbook checkout.
  export ANSIBLE_ROLES_PATH="$ANSIBLE_CACHE_DIR"/roles:"${PLAYBOOK_PATH:A}"/roles
  export ANSIBLE_COLLECTIONS_PATH="$ANSIBLE_CACHE_DIR"/collections:"${PLAYBOOK_PATH:A}"/collections
}

configure-vault-password() {
  echo "$VAULT_PASSWORD" > .vault_password
}

configure-inventory() {
  if [ -f "$PLAYBOOK_PATH"/"$INVENTORY" ]; then
    # It's a file
    export ANSIBLE_INVENTORY="$PLAYBOOK_PATH"/"$INVENTORY"
  else
    # It's a string; assume list of hosts. We append a comma in order to make it a list, even if there is only one host.
    export ANSIBLE_INVENTORY="$INVENTORY",
  fi
}

configure-extra-vars() {
  # jinja2-cli does not accept the template from STDIN, otherwise this could become a single
  # jinja2 -D pwd="$PWD" - <<<"$EXTRA_VARS" | tee extra-variables.yml
  echo "$EXTRA_VARS" > extra-variables.j2.yml
  jinja2 -D pwd="$PWD" extra-variables.j2.yml -o extra-variables.yml
}

sha256() {
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum "$1" | cut -d' ' -f1
  else
    shasum -a 256 "$1" | cut -d' ' -f1
  fi
}

install-roles() {
  local requirements="$PLAYBOOK_PATH"/requirements.yml
  local stamp="$ANSIBLE_CACHE_DIR"/roles.stamp
  local max_age=${ROLE_CACHE_MAX_AGE_SECONDS:-86400}
  local checksum
  checksum=$(sha256 "$requirements")

  mkdir -p "$ANSIBLE_CACHE_DIR"/roles

  if (( max_age > 0 )) && [ -f "$stamp" ]; then
    local recorded_checksum recorded_time
    recorded_checksum=$(sed -n 1p "$stamp")
    recorded_time=$(sed -n 2p "$stamp")
    if [[ "$recorded_checksum" == "$checksum" && "$recorded_time" == <-> ]] \
        && (( $(date +%s) - recorded_time < max_age )); then
      echo "Using cached Ansible roles (refreshed $(( $(date +%s) - recorded_time ))s ago)"
      return
    fi
  fi

  # roles_path keeps installed roles unless forced, even when requirements.yml
  # or a branch changes; force so a refresh actually fetches the latest roles.
  ansible-galaxy install --role-file "$requirements" --force
  printf '%s\n%s\n' "$checksum" "$(date +%s)" > "$stamp"
}

run-play() {
  ansible-playbook \
    --extra-vars @extra-variables.yml \
    --vault-password-file .vault_password \
    "$PLAYBOOK_PATH"/"$PLAYBOOK_NAME"
}

main "$@"

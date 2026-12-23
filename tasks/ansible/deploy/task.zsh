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
TASK_DIR=${0:A:h}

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

install-roles() {
  python "$TASK_DIR"/install_roles.py \
    --requirements "$PLAYBOOK_PATH"/requirements.yml \
    --cache-dir "$ANSIBLE_CACHE_DIR" \
    --max-age "${ROLE_CACHE_MAX_AGE_SECONDS:-86400}"
}

run-play() {
  ansible-playbook \
    --extra-vars @extra-variables.yml \
    --vault-password-file .vault_password \
    "$PLAYBOOK_PATH"/"$PLAYBOOK_NAME"
}

main "$@"

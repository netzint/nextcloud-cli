#!/bin/bash

cd "$(dirname "${BASH_SOURCE[0]}")" || exit 1
# shellcheck source=/dev/null
source ./ldap.env

occ() { docker exec --user www-data nextcloud-fpm php occ "$@"; }
occ ldap:delete-config s01 2>/dev/null || true
occ ldap:create-empty-config
occ ldap:set-config s01 hasMemberOfFilterSupport       1
occ ldap:set-config s01 ldapAgentName                  "$LDAPBINDUSER"
occ ldap:set-config s01 ldapAgentPassword              "$LDAPBINDPW"
occ ldap:set-config s01 ldapBase                       "$LDAPBASEDN"
occ ldap:set-config s01 ldapBaseUsers                  "${LDAPUSERBASE:-$LDAPBASEDN}"
occ ldap:set-config s01 ldapBaseGroups                 "${LDAPGROUPBASE:-$LDAPBASEDN}"
occ ldap:set-config s01 ldapConfigurationActive        1
occ ldap:set-config s01 ldapEmailAttribute             mail
occ ldap:set-config s01 ldapExperiencedAdmin           0
occ ldap:set-config s01 ldapExpertUsernameAttr         sAMAccountName
occ ldap:set-config s01 ldapExtStorageHomeAttribute    sophomorixIntrinsic2
occ ldap:set-config s01 ldapGidNumber                  gidNumber
occ ldap:set-config s01 ldapGroupDisplayName           cn
occ ldap:set-config s01 ldapGroupFilter                "$LDAPGROUPFILTER"
occ ldap:set-config s01 ldapGroupFilterObjectclass     group
occ ldap:set-config s01 ldapGroupMemberAssocAttr       member
occ ldap:set-config s01 ldapHost                       "$LDAPHOST"
occ ldap:set-config s01 ldapLoginFilter                '(&(&(|(objectclass=person)))(samaccountname=%uid))'
occ ldap:set-config s01 ldapLoginFilterEmail           0
occ ldap:set-config s01 ldapLoginFilterMode            0
occ ldap:set-config s01 ldapLoginFilterUsername        1
occ ldap:set-config s01 ldapMatchingRuleInChainState   unknown
occ ldap:set-config s01 ldapNestedGroups               0
occ ldap:set-config s01 ldapPagingSize                 500
occ ldap:set-config s01 ldapPort                       "$LDAPPORT"
occ ldap:set-config s01 ldapTLS                        0
occ ldap:set-config s01 ldapUserAvatarRule             default
occ ldap:set-config s01 ldapUserDisplayName            displayname
occ ldap:set-config s01 ldapUserFilter                 '(&(|(objectclass=person))(!(sophomorixAdminClass=attic))(|(sophomorixRole=teacher)(sophomorixRole=student)(sophomorixRole=examuser)(sophomorixRole=globaladministrator)(sophomorixRole=schooladministrator)))'
occ ldap:set-config s01 ldapUserFilterMode             1
occ ldap:set-config s01 ldapUserFilterObjectclass      person
occ ldap:set-config s01 ldapUuidGroupAttribute         auto
occ ldap:set-config s01 ldapUuidUserAttribute          auto
occ ldap:set-config s01 turnOffCertCheck               0
occ ldap:set-config s01 turnOnPasswordChange           0
occ ldap:set-config s01 useMemberOfToDetectMembership  1
occ config:system:set skeletondirectory --value=""

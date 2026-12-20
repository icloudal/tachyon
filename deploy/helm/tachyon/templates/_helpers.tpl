{{- define "tachyon.labels" -}}
app.kubernetes.io/part-of: tachyon
app.kubernetes.io/managed-by: {{ .Release.Service }}
helm.sh/chart: {{ .Chart.Name }}-{{ .Chart.Version }}
{{- end -}}

{{- define "tachyon.podSecurity" -}}
runAsNonRoot: true
runAsUser: 10001
runAsGroup: 10001
fsGroup: 10001
seccompProfile:
  type: RuntimeDefault
{{- end -}}

{{- define "tachyon.containerSecurity" -}}
allowPrivilegeEscalation: false
readOnlyRootFilesystem: true
privileged: false
capabilities:
  drop: ["ALL"]
{{- end -}}

{{- define "tachyon.appEnv" -}}
- name: DJANGO_SECRET_KEY
  valueFrom: {secretKeyRef: {name: {{ .Values.existingSecret }}, key: DJANGO_SECRET_KEY}}
- name: DB_PASSWORD
  valueFrom: {secretKeyRef: {name: {{ .Values.existingSecret }}, key: DB_PASSWORD}}
- name: TACHYON_ENCRYPTION_KEYS
  valueFrom: {secretKeyRef: {name: {{ .Values.existingSecret }}, key: TACHYON_ENCRYPTION_KEYS}}
{{- if .Values.oidc.issuer }}
- name: TACHYON_OIDC_CLIENT_SECRET
  valueFrom: {secretKeyRef: {name: {{ .Values.existingSecret }}, key: TACHYON_OIDC_CLIENT_SECRET}}
{{- end }}
{{- if .Values.ldap.url }}
- name: TACHYON_LDAP_BIND_PASSWORD
  valueFrom: {secretKeyRef: {name: {{ .Values.existingSecret }}, key: TACHYON_LDAP_BIND_PASSWORD}}
{{- end }}
# Optional: ohne Schlüssel im Secret lässt sich das Token in der Oberfläche setzen
- name: TACHYON_METRICS_TOKEN
  valueFrom: {secretKeyRef: {name: {{ .Values.existingSecret }}, key: TACHYON_METRICS_TOKEN, optional: true}}
{{- if .Values.smtp.passwordFromSecret }}
- name: TACHYON_SMTP_PASSWORD
  valueFrom: {secretKeyRef: {name: {{ .Values.existingSecret }}, key: TACHYON_SMTP_PASSWORD}}
{{- end }}
{{- end -}}

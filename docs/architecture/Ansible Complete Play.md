# IIS demo platform Ansible: the complete play, in order

Every top-level task, grouped by stage. Task names are taken straight from the project files.


## A. On your machine: launch the installer host
*playbooks/bastion-install.yml (play 1) -> roles/bastion/tasks/create.yml*

Asks for the Red Hat login, AWS region/profile, base domain and (optionally) an offline token, then creates everything the installer host needs in AWS and boots a RHEL 9 instance.

1. Check the answers
2. Identify the AWS caller
3. Show which AWS account will be used
4. Find this machine's public IP for the SSH rule
5. Work out the SSH source range
6. Create the SSH key for the installer host
7. Register the public key with AWS
8. Find the default VPC
9. Require a default VPC
10. Find a default subnet
11. Create the security group
12. Create the role the installer host uses
13. Create the instance profile
14. Look for RHEL 9 Cloud Access images
15. Look for RHEL 9 on-demand images
16. Choose the newest image
17. Say which image was chosen
18. Launch the installer host
19. Wait for SSH on the installer host
20. Add the installer host to the inventory for the next play

## B. On the installer host: prepare and start the build
*playbooks/bastion-install.yml (play 2) -> roles/bastion/tasks/install.yml*

Registers RHEL with your subscription, installs tools, copies this project over, gets the pull secret, then runs site.yml in the background and brings the login details back.

21. Wait for the installer host to accept connections
22. Register the host with your Red Hat account
23. Install the packages the build needs
24. Create the project folder
25. Copy this project to the installer host
26. Check for a local pull secret
27. Copy the pull secret
28. Download the pull secret with the Red Hat offline token
29. Require a pull secret
30. Create the Python environment
31. Install the Ansible collections
32. Write the settings for the build
33. Start the build on the installer host
34. Say where the build log is
35. Wait for the build to finish
36. Show the end of the build log
37. Report the build result
38. Stop if the build failed
39. Bring the cluster login details back
40. Cluster is ready

##    B2. Pull secret by offline token (only if no local pull-secret.json)
*roles/bastion/tasks/pull_secret.yml*

Exchanges the offline token for an access token and downloads the pull secret.

41. Get an access token
42. Download the pull secret
43. Save the pull secret

## C1. Preflight (site.yml -> 00-preflight.yml)
*roles/aws_preflight*

Fails early on a bad setting, missing pull secret, no public Route 53 zone, unavailable instance type or too little GPU quota.

44. Check required settings
45. Check the GPU setting matches the instance type
46. Check the Red Hat pull secret exists
47. Require the pull secret
48. Identify the AWS caller
49. Show which AWS account will be used
50. Look up the Route 53 hosted zone for the base domain
51. Require a public hosted zone for the base domain
52. Check whether the AWS CLI is available
53. Check the instance type is offered in the region
54. Warn if the instance type is not offered
55. Read the GPU on-demand vCPU quota
56. Warn if the GPU vCPU quota is too low
57. Preflight finished

## C2. Cluster tools (10-cluster.yml, play 1)
*roles/ocp_tools*

Downloads openshift-install and oc.

58. Pick the installer build for this machine
59. Stop if this machine type has no installer build
60. Create the tools directory
61. Download and unpack openshift-install
62. Download and unpack the oc client

## C3. Single-node OpenShift (10-cluster.yml, play 1)
*roles/sno_cluster*

Renders install-config.yaml (one control-plane node, no workers) and runs the installer. Skips if the cluster already exists.

63. Create the working directories
64. Create an SSH key for emergency node access
65. Read the SSH public key
66. Check whether the cluster was already created
67. Render install-config.yaml
68. Keep a copy of install-config.yaml
69. Create the cluster (about 45 to 60 minutes)
70. Wait for the installation to complete
71. Read the cluster metadata
72. Remember the cluster id
73. Cluster is up

## C4. Admin user (10-cluster.yml, play 2)
*roles/ocp_admin*

Adds an htpasswd identity provider and makes your user cluster-admin.

74. Compute the htpasswd entry
75. Store the htpasswd file as a secret
76. Add the htpasswd identity provider to the OAuth configuration
77. Make the user a cluster admin
78. Give the authentication operator a moment to notice the change
79. Wait for the authentication operator to settle
80. Admin user ready

## C5. GPU stack (20-gpu.yml, only when gpu_enabled is true)
*roles/gpu_stack -> roles/olm_operator*

Installs Node Feature Discovery and the NVIDIA GPU Operator. Skipped in the default CPU-only build.

81. Install the Node Feature Discovery operator
82. Install the NVIDIA GPU operator
83. Wait for the GPU ClusterPolicy to be ready
84. Read the node
85. GPU is available

## C6. OpenShift AI (30-openshift-ai.yml)
*roles/openshift_ai -> roles/olm_operator*

Checks storage, installs the OpenShift AI operator and creates the DataScienceCluster.

86. Read storage classes
87. Require a default storage class
88. Install the Red Hat OpenShift AI operator
89. Wait for the DataScienceCluster API to exist
90. Create the DataScienceCluster
91. Wait for OpenShift AI to be ready
92. OpenShift AI is ready

##    Shared helper: install one operator
*roles/olm_operator*

Namespace, OperatorGroup, channel check, Subscription, wait for CSV and readiness.

93. Validate role inputs
94. Create the namespace for {{ olm_package }}
95. Create the OperatorGroup for {{ olm_package }}
96. Read the catalog entry for {{ olm_package }}
97. Choose the channel for {{ olm_package }}
98. Check the channel exists for {{ olm_package }}
99. Subscribe to {{ olm_package }}
100. Wait for a CSV to be chosen for {{ olm_package }}
101. Wait for the operator to be ready: {{ olm_package }}
102. Create operands from the operator examples of {{ olm_package }}

## C7. Policy and app checks (40-policy.yml)
*roles/policy*

Loads policy/*.yml and apps/*.yml, checks them against the white paper rules and the app contract, then publishes the policy as ConfigMaps (gateway, data and evidence namespaces) tagged with the git commit.

103. Load the policy files
104. Find the app manifests
105. Read each app manifest
106. Keep the loaded manifests
107. Load the policy files and app manifests
108. Work out the names used by the checks
109. Every data class has exactly one routing rule
110. Routing rules only name destinations that exist
111. A class that may not leave never routes to an external destination
112. The routing settings are valid
113. Guardrails are independent of the model and cover PII both ways
114. Applications hold no provider keys
115. Policy files contain no secrets
116. The audit record has the fields the screens need
117. Work out the names used by the platform checks
118. Destinations are well formed
119. A destination that needs a GPU is only enabled when gpu_enabled is true
120. No data class is used to train a model
121. Only roles that may reveal a masked value are named for revealing
122. The data gateway keeps its stage order and reviews both uploads and flagged requests
123. Screening runs on an enabled destination that is allowed to see restricted data
124. The private space stays private
125. Work out the names used by the app checks
126. App names and hostnames are unique and well formed
127. Every app declares what the white paper contract requires
128. Apps use roles and data classes that exist
129. Every model call uses only data classes the app is allowed to handle
130. An enabled app needs the apps it depends on
131. Apps hold no provider keys
132. A private store uses a class that may not leave the bank
133. Every model call names a capability that some destination offers
134. Find enabled features that nothing can serve
135. Every enabled feature can be served by an enabled destination
136. Report what each switched-off app or feature would need
137. Policy and app manifests are valid
138. Read the git commit of the policy files
139. Create the platform namespaces that hold policy
140. Apply each policy file as a ConfigMap in each namespace

## C8. Platform core and identity (45-platform.yml)
*roles/platform_core, roles/identity -> roles/olm_operator*

Creates the platform namespaces and two Postgres databases, builds the evidence table from audit.yml, installs Keycloak and creates the realm with the roles from access.yml and the demo users.

141. Load the policy (the evidence table follows its audit fields)
142. Create the platform namespaces
143. Create the secrets directory
144. Generate a password for each database once, and keep it
145. Create the database secrets
146. Run the databases
147. Wait for the databases to be ready
148. Create the evidence table from the required audit fields
149. Build the table statement
150. Find the evidence database pod
151. Create the evidence table
152. Load the policy so the realm uses the roles in access.yml
153. Install the Red Hat build of Keycloak operator
154. Generate the demo user passwords once
155. Create the Keycloak instance
156. Expose Keycloak through an OpenShift route
157. Wait for Keycloak to be ready
158. Create the realm with the roles from policy/access.yml
159. Read the Keycloak admin credentials
160. Get an admin token
161. Create the realm
162. Create a realm role for each role in policy/access.yml
163. Create the demo users
164. Look up each demo user
165. Look up each realm role
166. Give each demo user their role

## C9. Shared gateway services (50-services.yml)
*roles/platform_services*

Deploys the user gateway, guardrails, router, data gateway services and evidence dashboards that have an image set; the rest are listed as not deployed.

167. Load the policy
168. Work out which services have an image
169. Build the list of policy ConfigMaps every service mounts
170. Split the services into deployed and skipped
171. Say which services are not deployed yet
172. Deploy each service that has an image
173. Record the services in a registry ConfigMap
174. Deploy {{ svc.name }}
175. Create the cluster service for {{ svc.name }}
176. Create the route for {{ svc.name }}

## C10. Apps (60-apps.yml, or app-add.yml for one)
*roles/app_onboard*

For each enabled manifest in apps/: namespace, network rules (gateways and sign-in only), sign-in client, registration with the gateways, and the app itself if an image is set.

177. Load the policy and the app manifests
178. Check the manifests before changing the cluster
179. Choose the apps to onboard
180. Stop if the named app is missing or switched off
181. Get a Keycloak admin token
182. Onboard each app
183. Check each onboarded app against the platform contract
184. Build the registry of enabled apps
185. Publish the app registry the gateways read
186. Where to find each app
187. Read the Keycloak admin credentials
188. Get an admin token
189. Create the namespace for {{ a.name }}
190. Limit network access (DNS, gateways and sign-in only) for {{ a.name }}
191. Create the sign-in client for {{ a.name }}
192. Register the app with the gateways: {{ a.name }}
193. Deploy the app {{ a.name }}
194. Set the settings every app receives for {{ a.name }}
195. Run the app {{ a.name }}

## C11. Contract check (70-conformance.yml)
*roles/app_onboard/tasks/conformance.yml*

Re-checks every enabled app on the live cluster against policy/app-contract.yml. Runs after each app is added, at the end of site.yml, and on demand.

196. Read the namespace for {{ a.name }}
197. Read the network rules for {{ a.name }}
198. Read the gateway registration for {{ a.name }}
199. Read the secrets in the namespace of {{ a.name }}
200. Read the pods of {{ a.name }}
201. Look for the sign-in client of {{ a.name }}
202. Check the platform contract for {{ a.name }}
203. Report the contract result for {{ a.name }}

## Day 2: policy and app check (41-policy-check.yml)
*roles/policy/tasks/check.yml*

Runs the policy, platform and app-manifest checks offline, no cluster or AWS needed.


## Day 2: remove an app (app-remove.yml)
*playbooks/app-remove.yml*

Deletes one app's namespace, gateway registration and sign-in client: -e app=<name>.


## Day 2: status (status.yml)
*playbooks/status.yml*

Prints OpenShift version, nodes, GPU state, OpenShift AI phase and the console URL.


## Day 2: power (power.yml)
*playbooks/power.yml*

Stops or starts the cluster's EC2 instance to save money.


## Day 2: destroy (destroy.yml)
*playbooks/destroy.yml*

Deletes the cluster with openshift-install; needs confirm_destroy=<cluster name>.


## Teardown (bastion-teardown.yml)
*roles/bastion find / destroy_cluster / delete*

Finds the installer host, destroys the cluster from it, then removes the host, security group, IAM role and key pair.

204. Find the installer host
205. Require the installer host to be running so the cluster can be destroyed first
206. Add a running installer host to the inventory
207. Say what was found
208. Require confirmation before the cluster is destroyed
209. Destroy the cluster
210. Require confirmation
211. Terminate the installer host
212. Remove the security group
213. Remove the instance profile
214. Remove the role
215. Remove the key pair


_215 tasks listed._

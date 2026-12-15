# IIS demo framework Ansible: the complete play, in order

*Updated 15 Dec 2026: the shared services now include the router and the evidence services (API, audit screen, usage screen), the data gateway, and sign-in clients for each screen; Keycloak is the community operator, 50-services builds the images on the cluster, and multi-service demos (Amboy) are built and run from a deploy folder.*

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

Fails early on a bad setting, missing pull secret, no public Route 53 zone, unavailable instance type too little GPU quota, or a standard vCPU quota that cannot hold the cluster (checks the stack profile and node counts too).

44. Check the stack profile
45. Check required settings
46. Check the node counts
47. Check the Red Hat pull secret exists
48. Require the pull secret
49. Identify the AWS caller
50. Show which AWS account will be used
51. Look up the Route 53 hosted zone for the base domain
52. Require a public hosted zone for the base domain
53. Check whether the AWS CLI is available
54. Work out the instance types the cluster uses
55. Check the instance types are offered in the region
56. Warn if an instance type is not offered
57. Read the GPU on-demand vCPU quota
58. Warn if the GPU vCPU quota is too low
59. Read the standard on-demand vCPU quota
60. Work out the vCPUs the cluster needs
61. Stop if the standard vCPU quota cannot hold the cluster
62. Warn if the standard vCPU quota will not allow full scale-out
63. Preflight finished

## C2. Cluster tools (10-cluster.yml, play 1)
*roles/ocp_tools*

Checks the installer download exists for ocp_version (default stable-5.0), then downloads openshift-install and oc.

64. Pick the installer build for this machine
65. Stop if this machine type has no installer build
66. Check the installer download exists for {{ ocp_version }}
67. Stop if the installer download is not there
68. Create the tools directory
69. Download and unpack openshift-install
70. Download and unpack the oc client

## C3. OpenShift cluster (10-cluster.yml, play 1)
*roles/ocp_cluster*

Renders install-config.yaml (three control-plane nodes and two workers in three zones, Mint credentials) and runs the installer. Skips if the cluster already exists.

71. Create the working directories
72. Create an SSH key for emergency node access
73. Read the SSH public key
74. Check whether the cluster was already created
75. Render install-config.yaml
76. Keep a copy of install-config.yaml
77. Create the cluster (about 45 to 60 minutes)
78. Wait for the installation to complete
79. Read the cluster metadata
80. Remember the cluster id
81. Cluster is up

## C4. Admin user (10-cluster.yml, play 2)
*roles/ocp_admin*

Adds an htpasswd identity provider and makes your user cluster-admin.

82. Compute the htpasswd entry
83. Store the htpasswd file as a secret
84. Add the htpasswd identity provider to the OAuth configuration
85. Make the user a cluster admin
86. Give the authentication operator a moment to notice the change
87. Wait for the authentication operator to settle
88. Admin user ready

## C4b. Autoscaling pools (10-cluster.yml, play 3)
*roles/ocp_machinesets*

Creates the compute MachineSets (two zones), the GPU MachineSet (when gpu_enabled), their MachineAutoscalers and a ClusterAutoscaler. New pools copy the installer's worker provider settings.

89. Read the cluster metadata
90. Remember the cluster id
91. Read the existing MachineSets
92. Describe the pools
93. Create the MachineSet for pool {{ item.role }}
94. Create the ClusterAutoscaler
95. Create the MachineAutoscaler for pool {{ item.role }}
96. Pools are defined

## C5. GPU stack (20-gpu.yml, only when gpu_enabled is true)
*roles/ocp_stack/tasks/gpu.yml*

Installs Node Feature Discovery and the NVIDIA GPU Operator from the manifests in stack-ocp5/ (stack/ for the upstream profile); the GPU Operator channel is chosen from the cluster catalog (v26.7 preferred), then the NFD instance and GPU ClusterPolicy.

97. Create the platform namespaces
98. Install the GPU-related operators
99. Create the Node Feature Discovery instance and the GPU ClusterPolicy
100. GPU operator is installed
101. Create the platform namespaces

## C6. OpenShift AI and the OpenShift stack (30-openshift-ai.yml)
*roles/ocp_stack/tasks/openshift_ai.yml*

Profile ocp5 (default): installs EFS CSI and cert-manager, then OpenShift AI 3.x (channel chosen from the catalog, stable-3.x preferred) and the DataScienceCluster v2 (KServe Standard mode). Profile upstream: the ai-demo-stack-aws operators, OpenShift AI 2.25, Knative Serving and the mesh member roll.

102. Read storage classes
103. Require a default storage class
104. Create the platform namespaces
105. Install the platform operators for the chosen stack profile
106. Install the Red Hat OpenShift AI operator
107. Create the DataScienceCluster
108. Create Knative Serving
109. Wait for OpenShift AI to be ready
110. Add the application namespaces to the mesh
111. OpenShift AI and the platform stack are ready

##    Shared helper: apply a vendored operator manifest
*roles/ocp_stack/tasks/operator.yml*

Reads the operator's catalog entry, picks the update channel (explicit setting, then preferred list, then catalog default, and stops with the list if none fits), applies the manifest (namespace, operator group, subscription) and waits for the operator to be ready.

112. Read the catalog entry for {{ stack_op.name }}
113. Choose the update channel for {{ stack_op.name }}
114. Pick the channel for {{ stack_op.name }}
115. Stop if the channel is not offered for {{ stack_op.name }}
116. Say which channel is used for {{ stack_op.name }}
117. Apply the subscription for {{ stack_op.name }}
118. Wait for a CSV to be chosen for {{ stack_op.name }}
119. Wait for the operator to be ready: {{ stack_op.name }}

##    Shared helper: install one operator
*roles/olm_operator*

Namespace, OperatorGroup, channel check, Subscription, wait for CSV and readiness.

120. Validate role inputs
121. Create the namespace for {{ olm_package }}
122. Create the OperatorGroup for {{ olm_package }}
123. Read the catalog entry for {{ olm_package }}
124. Choose the channel for {{ olm_package }}
125. Check the channel exists for {{ olm_package }}
126. Subscribe to {{ olm_package }}
127. Wait for a CSV to be chosen for {{ olm_package }}
128. Wait for the operator to be ready: {{ olm_package }}
129. Create operands from the operator examples of {{ olm_package }}

## C7. Policy and app checks (40-policy.yml)
*roles/policy*

Loads platform/policy/*.yml and demos/*/demo.yml, checks them against the white paper rules and the demo contract, then publishes the policy as ConfigMaps (gateway, data and evidence namespaces) labelled with a checksum of the policy files.

130. Load the policy files
131. Find the demo manifests
132. List the demo manifests
133. Read each app manifest
134. Keep the loaded manifests
135. Load the policy files and app manifests
136. Work out the names used by the checks
137. Every data class has exactly one routing rule
138. Routing rules only name destinations that exist
139. A class that may not leave never routes to an external destination
140. The routing settings are valid
141. Guardrails are independent of the model and cover PII both ways
142. Applications hold no provider keys
143. Policy files contain no secrets
144. The audit record has the fields the screens need
145. Work out the names used by the platform checks
146. Destinations are well formed
147. A destination that needs a GPU is only enabled when gpu_enabled is true
148. No data class is used to train a model
149. Only roles that may reveal a masked value are named for revealing
150. The data gateway keeps its stage order and reviews both uploads and flagged requests
151. Screening runs on an enabled destination that is allowed to see restricted data
152. The private space stays private
153. Work out the names used by the app checks
154. App names and hostnames are unique and well formed
155. Every app declares what the white paper contract requires
156. Apps use roles and data classes that exist
157. Every model call uses only data classes the app is allowed to handle
158. An enabled app needs the apps it depends on
159. Look for the source of apps that are built on the cluster
160. An app with image internal has a Dockerfile to build
161. Apps hold no provider keys
162. A private store uses a class that may not leave the bank
163. Every model call names a capability that some destination offers
164. Find enabled features that nothing can serve
165. Every enabled feature can be served by an enabled destination
166. Report what each switched-off app or feature would need
167. Policy and app manifests are valid
168. Checksum the policy files
169. Work out a version label from the content of the policy files
170. Create the platform namespaces that hold policy
171. Apply each policy file as a ConfigMap in each namespace

## C8. Platform core and identity (45-platform.yml)
*roles/platform_core, roles/identity -> roles/olm_operator*

Creates the platform namespaces and two Postgres databases, builds the evidence table from audit.yml, installs the community Keycloak operator (the Red Hat build is not in the OpenShift 5.0 catalog) and creates the realm with the roles from access.yml and the demo users.

172. Load the policy (the evidence table follows its audit fields)
173. Create the platform namespaces
174. Create the secrets directory
175. Generate a password for each database once, and keep it
176. Create the database secrets
177. Run the databases
178. Wait for the databases to be ready
179. Create the evidence table from the required audit fields
180. Build the table statement
181. Find the evidence database pod
182. Create the evidence table
183. Load the policy so the realm uses the roles in access.yml
184. Install the Keycloak operator
185. Generate the demo user passwords once
186. Create the Keycloak instance
187. Expose Keycloak through an OpenShift route
188. Wait for Keycloak to be ready
189. Create the realm with the roles from policy/access.yml
190. Read the Keycloak admin credentials
191. Get an admin token
192. Create the realm
193. Create a realm role for each role in policy/access.yml
194. Create the demo users
195. Look up each demo user
196. Look up each realm role
197. Give each demo user their role

## C9. Shared gateway services (50-services.yml)
*playbooks/service-build.yml, then roles/platform_services*

First builds the images for every folder under platform/services/ that has a Dockerfile (user gateway, guardrails, router, data gateway and evidence) in the shared iis-build namespace and lets the namespaces that run them pull the images. Then deploys every service that has an image: the user gateway, guardrails and router (iis-gateway), the intake agent, review queue and approved catalog with Presidio (iis-data), and the evidence API, audit screen and usage screen (iis-evidence). It wires in the provider key and the evidence database login, generates the screening key once, and creates the sign-in clients for the reviewer, audit and usage screens.

198. Find the services that have a Dockerfile
199. Pick the services to build
200. Narrow to one service when asked
201. Create the build namespace
202. Create the image stream and build config for each service
203. Let the gateway namespaces pull the images
204. Upload the source and build each service (waits for the result)
205. Load the policy
206. Look for the provider key file
207. Keep the provider key where only the gateway can read it
208. Warn when there is no provider key
209. Give the services access to the evidence database
210. Work out which services have an image
211. Build the list of policy ConfigMaps every service mounts
212. Split the services into deployed and skipped
213. Say which services are not deployed yet
214. Generate the screening key once, and keep it
215. Give the data services their screening key
216. Let the data services find which app is calling
217. Run Presidio, the screening step's first detector
218. Get a sign-in token for the identity provider's admin API
219. Create the sign-in client for the reviewer screen
220. Find the reviewer screen's sign-in client
221. Keep the reviewer screen's sign-in client current
222. Set up the sign-in for the audit and HR screens
223. Create the sign-in client: {{ ui.id }}
224. Find the sign-in client: {{ ui.id }}
225. Keep the sign-in client current: {{ ui.id }}
226. Deploy each service that has an image
227. Record the services in a registry ConfigMap
228. Let the gateway find which namespace a caller is in
229. Settings every service gets: {{ svc.name }}
230. Deploy {{ svc.name }}
231. Create the cluster service for {{ svc.name }}
232. Create the route for {{ svc.name }}

## C10. Demos (60-apps.yml, or app-add.yml for one)
*roles/app_onboard*

For each enabled demos/<name>/demo.yml: namespace, network rules (the demo's own namespace, DNS, the gateways and sign-in only), sign-in client, registration with the gateways, and the demo itself if an image is set. An image of internal is the one built by app-build.yml. A demo made of several services (Amboy) has a deploy block in its demo.yml: its images are built by app-build.yml, and its namespace gets a secret created once, ConfigMaps made from files in the demo folder, the kustomize folder applied, a route, and a wait for every setup job and service.

233. Load the policy and the app manifests
234. Check the manifests before changing the cluster
235. Choose the apps to onboard
236. Stop if the named app is missing or switched off
237. Get a Keycloak admin token
238. Onboard each app
239. Check each onboarded app against the platform contract
240. Build the registry of enabled apps
241. Publish the app registry the gateways read
242. Where to find each app
243. Read the Keycloak admin credentials
244. Get an admin token
245. Create the namespace for {{ a.name }}
246. Limit network access (DNS, gateways and sign-in only) for {{ a.name }}
247. Create the sign-in client for {{ a.name }}
248. Register the app with the gateways: {{ a.name }}
249. Let the app namespace pull its image for {{ a.name }}
250. Deploy the app {{ a.name }}
251. Set the settings every app receives for {{ a.name }}
252. Run the app {{ a.name }}
253. Build and run the services of a multi-service app: {{ a.name }}
254. Check the deploy folder exists for {{ a.name }}
255. Stop if the deploy folder is missing for {{ a.name }}
256. Look for the existing secret: {{ a.deploy.secret.name }}
257. Generate the secret values (fresh for every entry set to random): {{ a.deploy.secret.name }}
258. Create the secret once, kept on later runs so stored data stays readable: {{ a.deploy.secret.name }}
259. Create the ConfigMaps from files in the demo folder: {{ a.name }}
260. Apply the deploy folder: {{ a.name }}
261. Open the route: {{ a.name }}
262. Wait for the setup jobs (schema, buckets, vault key): {{ a.name }}
263. Wait for every service to be ready: {{ a.name }}

## C11. Contract check (70-conformance.yml)
*roles/app_onboard/tasks/conformance.yml*

Re-checks every enabled demo on the live cluster against platform/policy/app-contract.yml. Runs after each app is added, at the end of site.yml, and on demand.

264. Read the namespace for {{ a.name }}
265. Read the network rules for {{ a.name }}
266. Read the gateway registration for {{ a.name }}
267. Read the secrets in the namespace of {{ a.name }}
268. Read the pods of {{ a.name }}
269. Look for the sign-in client of {{ a.name }}
270. Check the platform contract for {{ a.name }}
271. Report the contract result for {{ a.name }}

## Day 2: policy and app check (41-policy-check.yml)
*roles/policy/tasks/check.yml*

Runs the policy, platform and demo-manifest checks offline, no cluster or AWS needed.


## Day 2: new demo (app-new.yml, ./iis new)
*playbooks/app-new.yml*

Creates demos/<name>/demo.yml and the demos/<name>/app/ starter (stdlib Python, header contract client, Dockerfile). No cluster needed: -e app=<name>.

272. Create a new demo from the starter
273. Check the app name
274. Look for an existing app with this name
275. Stop if the app already exists
276. Create the demo folder
277. Write the manifest
278. Copy the starter app
279. Say what to do next

## Day 2: build a demo image (app-build.yml)
*playbooks/app-build.yml -> roles/app_onboard/tasks/build_one.yml*

Builds the demo's image on the cluster in the shared iis-build namespace (binary build) so image: internal resolves to the internal registry. A demo with one image builds demos/<name>/app. A demo with a deploy.builds list in demo.yml builds each entry (a folder and an optional Dockerfile path), for example Amboy's two images.

280. Build the app image on the cluster
281. Load the policy and the app manifests
282. Find the app
283. Stop if the app has no manifest
284. Choose what to build
285. Check each build has a Dockerfile
286. Stop if there is nothing to build
287. Create the build namespace
288. Build each image
289. Create the image stream and build config: {{ b.name }}
290. Upload the source and build, waiting for the result: {{ b.name }}
291. Show the end of the build log: {{ b.name }}

## Day 2: check, build and onboard one demo (app-up.yml, ./iis up)
*playbooks/app-up.yml*

Runs 41-policy-check, app-build and app-add in one go: -e app=<name>.


## Day 2: remove a demo (app-remove.yml)
*playbooks/app-remove.yml*

Deletes one demo's namespace, gateway registration and sign-in client: -e app=<name>.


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

292. Find the installer host
293. Require the installer host to be running so the cluster can be destroyed first
294. Add a running installer host to the inventory
295. Say what was found
296. Require confirmation before the cluster is destroyed
297. Destroy the cluster
298. Require confirmation
299. Terminate the installer host
300. Remove the security group
301. Remove the instance profile
302. Remove the role
303. Remove the key pair


_262 tasks listed._

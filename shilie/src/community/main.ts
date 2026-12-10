import {createApp} from "vue";
import {createPinia} from "pinia";
import {createRouter,createWebHashHistory} from "vue-router";
import App from "./App.vue";
import "./style.css";
const empty={render:()=>null};
const router=createRouter({history:createWebHashHistory(),routes:[
 {path:"/help-requests",name:"help-requests",component:()=>import("./HelpView.vue")},
 {path:"/help-requests/new",name:"help-new",component:()=>import("./HelpView.vue")},
 {path:"/help-requests/:id",name:"help-detail",component:()=>import("./HelpView.vue")},
 {path:"/help-requests/:id/edit",name:"help-edit",component:()=>import("./HelpView.vue")},
 {path:"/cases/:id",name:"case-detail",component:()=>import("./CaseWorkspaceView.vue")},
 {path:"/my-participation",name:"my-participation",component:()=>import("./HelpView.vue")},
 {path:"/notifications",name:"notifications",component:()=>import("./NotificationsView.vue")},
 {path:"/admin/members",name:"admin-members",component:()=>import("./AdminMembersView.vue")},
 {path:"/admin/content-policy",name:"admin-content-policy",component:()=>import("./ContentPolicyView.vue")},
 {path:"/support/access",name:"support-access",component:()=>import("./SupportAccessView.vue")},
 {path:"/help-review",name:"help-review",component:()=>import("./HelpView.vue")},
 {path:"/questions",name:"questions",component:()=>import("./QuestionsView.vue")},
 {path:"/question-review",name:"question-review",component:()=>import("./QuestionsView.vue")},
 {path:"/question-reply-review",name:"question-reply-review",component:()=>import("./QuestionsView.vue")},
 {path:"/questions/new",name:"question-new",component:()=>import("./QuestionsView.vue")},
 {path:"/questions/:id",name:"question-detail",component:()=>import("./QuestionsView.vue")},
 {path:"/",name:"feed",component:empty},{path:"/topic/:id",name:"topic",component:empty},{path:"/edit/:id",name:"edit",component:empty},
 ...["write","mine","review","ask"].map(path=>({path:"/"+path,name:path,component:empty})),
 {path:"/:pathMatch(.*)*",redirect:"/"},
],scrollBehavior:(_to,_from,saved)=>saved||{top:0}});
createApp(App).use(createPinia()).use(router).mount("#app");

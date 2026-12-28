import {getChatGPTUser,chatGPTSignInPath,chatGPTSignOutPath} from "./chatgpt-auth";
import Console from "./console";
export const dynamic="force-dynamic";
export default async function Home(){
 const user=await getChatGPTUser();
 return <Console user={user?.userId||""} login={chatGPTSignInPath("/")} logout={chatGPTSignOutPath("/")}/>;
}

import "./globals.css";
import "./team.css";
export const metadata={title:"Sentinel Gate · Team console",description:"Run a camera or QR check, share visitor passes and view your group's online activity.",icons:{icon:"/sentinel.svg"}};
export default function RootLayout({children}:{children:React.ReactNode}){
 return <html lang="en"><body>{children}</body></html>
}

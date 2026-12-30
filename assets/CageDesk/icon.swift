import AppKit
for n in [16,32,128,256,512] {
 for k in 1...2 {
 let s=CGFloat(n*k)
 let im=NSImage(size:NSSize(width:s,height:s)); im.lockFocus()
 let tr=NSAffineTransform();tr.scale(by:s/1024);tr.concat()
 let shape=NSBezierPath(roundedRect:NSRect(x:96,y:96,width:832,height:832),xRadius:192,yRadius:192)
 NSGradient(starting:NSColor(red:0.06,green:0.15,blue:0.39,alpha:1),ending:NSColor(red:0.12,green:0.49,blue:0.96,alpha:1))!.draw(in:shape,angle:65)
 func rect(_ x:Int,_ y:Int,_ w:Int,_ h:Int,_ r:CGFloat,_ c:NSColor){
 c.setFill(); NSBezierPath(roundedRect:NSRect(x:x,y:y,width:w,height:h),xRadius:r,yRadius:r).fill()
 }
 rect(218,320,588,418,72,.white)
 rect(260,382,504,314,36,NSColor(red:0.06,green:0.16,blue:0.37,alpha:1))
 rect(290,416,105,246,18,NSColor.systemTeal)
 rect(425,416,309,246,18,NSColor.systemBlue)
 rect(480,258,64,88,8,.white);rect(368,222,288,44,22,.white)
 im.unlockFocus()
 let url=URL(fileURLWithPath:"CageDesk.iconset/icon_\(n)x\(n)"+(k==1 ? "":"@2x")+".png")
 try! NSBitmapImageRep(data:im.tiffRepresentation!)!.representation(using:.png,properties:[:])!.write(to:url)
 }
}

<?xml version='1.0' encoding='UTF-8'?>
<Project Type="Project" LVVersion="26008000">
  <Property Name="NI.LV.All.SourceOnly" Type="Bool">false</Property>
  <Property Name="NI.Project.Description" Type="Str">Dual-actuator load frame operator application. Native LabVIEW Web Browser front panel hosts the local authenticated controller UI.</Property>
  <Item Name="My Computer" Type="My Computer">
    <Property Name="CCSymbols" Type="Str">OS,Linux;CPU,x86_64;OS_hidden,Linux;CPU_hidden,x86_64</Property>
    <Property Name="IOScan.Faults" Type="Str" />
    <Property Name="IOScan.NetVarPeriod" Type="UInt">100</Property>
    <Property Name="IOScan.NetWatchdogEnabled" Type="Bool">false</Property>
    <Property Name="IOScan.Period" Type="UInt">10000</Property>
    <Property Name="IOScan.PowerupMode" Type="UInt">0</Property>
    <Property Name="IOScan.Priority" Type="UInt">9</Property>
    <Property Name="IOScan.ReportModeConflict" Type="Bool">true</Property>
    <Property Name="IOScan.StartEngineOnDeploy" Type="Bool">false</Property>
    <Property Name="NI.SortType" Type="Int">3</Property>
    <Property Name="specify.custom.address" Type="Bool">false</Property>
    <Item Name="LoadFrame.vi" Type="VI" URL="/home/ian-goodfellow/Projects/dual-actuator-load-frame/labview/LoadFrame.vi" />
    <Item Name="Dependencies" Type="Dependencies" />
    <Item Name="Build Specifications" Type="Build">
      <Item Name="LoadFrame" Type="EXE">
        <Property Name="App_INI_aliasGUID" Type="Str">{0ED959DB-167C-4330-8AFF-1688EAE0C3BF}</Property>
        <Property Name="App_INI_GUID" Type="Str">{A3B516A7-58C7-4E5F-9600-8EE951F47E29}</Property>
        <Property Name="App_INI_showDescriptionInRunTimeErrorDialog" Type="Bool">false</Property>
        <Property Name="App_serverConfig.httpPort" Type="Int">8002</Property>
        <Property Name="App_serverType" Type="Int">1</Property>
        <Property Name="Bld_autoIncrement" Type="Bool">false</Property>
        <Property Name="Bld_buildCacheID" Type="Str">{3F8B382D-C15D-4524-8DEE-459674BC3085}</Property>
        <Property Name="Bld_buildSpecName" Type="Str">LoadFrame</Property>
        <Property Name="Bld_excludeLibraryItems" Type="Bool">true</Property>
        <Property Name="Bld_excludePolymorphicVIs" Type="Bool">true</Property>
        <Property Name="Bld_excludeTypedefs" Type="Bool">true</Property>
        <Property Name="Bld_localDestDir" Type="Path">/home/ian-goodfellow/Projects/dual-actuator-load-frame/build/labview</Property>
        <Property Name="Bld_localDestDirType" Type="Str">relativeToCommon</Property>
        <Property Name="Bld_modifyLibraryFile" Type="Bool">true</Property>
        <Property Name="Bld_previewCacheID" Type="Str">{36C2D416-BC33-44F3-84EC-3C84689B78A5}</Property>
        <Property Name="Bld_version.major" Type="Int">1</Property>
        <Property Name="Bld_version.minor" Type="Int">1</Property>
        <Property Name="Bld_version.patch" Type="Int">0</Property>
        <Property Name="DestinationCount" Type="Int">3</Property>
        <Property Name="Destination[0].destName" Type="Str">LoadFrame</Property>
        <Property Name="Destination[0].path" Type="Path">/home/ian-goodfellow/Projects/dual-actuator-load-frame/build/labview/LoadFrame</Property>
        <Property Name="Destination[0].type" Type="Str">App</Property>
        <Property Name="Destination[1].destName" Type="Str">Support Directory</Property>
        <Property Name="Destination[1].path" Type="Path">/home/ian-goodfellow/Projects/dual-actuator-load-frame/build/labview/data</Property>
        <Property Name="Destination[2].destName" Type="Str">Destination Directory</Property>
        <Property Name="Destination[2].path" Type="Path">/home/ian-goodfellow/Projects/dual-actuator-load-frame/build/labview</Property>
        <Property Name="SourceCount" Type="Int">2</Property>
        <Property Name="Source[0].Container.applyDestination" Type="Bool">true</Property>
        <Property Name="Source[0].Container.applyInclusion" Type="Bool">true</Property>
        <Property Name="Source[0].Container.applyProperties" Type="Bool">true</Property>
        <Property Name="Source[0].itemID" Type="Ref">/My Computer</Property>
        <Property Name="Source[0].type" Type="Str">Container</Property>
        <Property Name="Source[1].destinationIndex" Type="Int">0</Property>
        <Property Name="Source[1].itemID" Type="Ref">/My Computer/LoadFrame.vi</Property>
        <Property Name="Source[1].propertiesCount" Type="Int">2</Property>
        <Property Name="Source[1].properties[0].type" Type="Str">Remove front panel</Property>
        <Property Name="Source[1].properties[0].value" Type="Bool">false</Property>
        <Property Name="Source[1].properties[1].type" Type="Str">Run when opened</Property>
        <Property Name="Source[1].properties[1].value" Type="Bool">true</Property>
        <Property Name="Source[1].sourceInclusion" Type="Str">TopLevel</Property>
        <Property Name="Source[1].type" Type="Str">VI</Property>
        <Property Name="TgtF_companyName" Type="Str">Load Frame Laboratory</Property>
        <Property Name="TgtF_internalName" Type="Str">LoadFrame</Property>
        <Property Name="TgtF_legalCopyright" Type="Str">Load frame project contributors</Property>
        <Property Name="TgtF_productName" Type="Str">Load Frame</Property>
        <Property Name="TgtF_targetfileGUID" Type="Str">{431E6042-454E-4075-84FD-F6671347D589}</Property>
        <Property Name="TgtF_targetfileName" Type="Str">LoadFrame</Property>
      </Item>
    </Item>
  </Item>
</Project>